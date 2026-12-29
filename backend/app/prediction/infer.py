"""Trusted-local model registry and explicit deterministic fallback."""
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from pathlib import Path
from threading import Lock
import json
from math import isfinite
from app.config import ROOT
from app.prediction.features import SCHEMA_VERSION,FEATURES,HORIZON_S,WINDOW_S

MODEL_DIR=ROOT/"artifacts"/"ml"
MODEL_MAX_AGE_DAYS=30
DETECTOR_VERSION="detector-v1"
_lock=Lock()
_cache={}


def load_model(model_dir=MODEL_DIR,now=None):
    """Only trusted locally generated artifacts. No user-supplied pickle/upload.

    The checksum detects accidental corruption, not a malicious local writer.
    """
    now=now or datetime.now(timezone.utc)
    model_dir=Path(model_dir)
    try:
        path=model_dir/"model.joblib"
        mp=model_dir/"manifest.json"
        manifest=json.loads(mp.read_text(encoding="utf-8"))
        if (manifest["source"]!="SYNTHETIC_ONLY" or manifest["feature_schema"]!=SCHEMA_VERSION
                or manifest["features"]!=list(FEATURES) or manifest["window_s"]!=WINDOW_S
                or manifest["horizon_s"]!=HORIZON_S or not 0<=manifest["threshold"]<=1):
            return None,None,"MODEL_SCHEMA_MISMATCH"
        trained=datetime.fromisoformat(manifest["generated_at"])
        if trained.tzinfo is None or now-trained>timedelta(days=MODEL_MAX_AGE_DAYS) or trained>now+timedelta(minutes=5):
            return None,manifest,"MODEL_STALE"
        import sklearn
        if manifest["sklearn_version"]!=sklearn.__version__:
            return None,manifest,"MODEL_VERSION_MISMATCH"
        stat=path.stat()
        key=(str(path.resolve()),stat.st_mtime_ns,stat.st_size,manifest["model_sha256"])
        with _lock:
            # Re-hash even cached files: a replaced/tampered file is never used.
            if sha256(path.read_bytes()).hexdigest()!=manifest["model_sha256"]:
                return None,manifest,"MODEL_CHECKSUM_MISMATCH"
            package=_cache.get(key)
            if package is None:
                import joblib
                package=joblib.load(path)
                if any(package[k]!=manifest[k] for k in ("model_version","feature_schema","features","threshold","horizon_s","sklearn_version")):
                    return None,manifest,"MODEL_METADATA_MISMATCH"
                if list(package["model"].classes_)!=[0,1]:
                    return None,manifest,"MODEL_CLASSES_MISMATCH"
                _cache.clear()
                _cache[key]=package
        return package,manifest,None
    except FileNotFoundError:
        return None,None,"MODEL_NOT_FOUND"
    except Exception:
        # Invalid/missing/unsupported artifacts must never become a score.
        return None,None,"MODEL_UNAVAILABLE"


def observed_alert(features,latest_ready):
    if latest_ready is False:
        return True,"OBSERVED_SERVICE_UNAVAILABLE"
    if features["request_count"]>=3:
        if (features["error_fraction"] or 0)>=.35:
            return True,"OBSERVED_HIGH_ERROR_RATE"
        if (features["timeout_fraction"] or 0)>=.25:
            return True,"OBSERVED_TIMEOUT_RATE"
    return False,"NO_OBSERVED_THRESHOLD_BREACH"


def predict(features,quality,latest_ready,package=None,reason=None,policy_horizon=HORIZON_S):
    observed,observed_reason=observed_alert(features,latest_ready)
    base={"observed_warning":observed,"observed_reason":observed_reason,"feature_json":features,
          "data_quality":quality,"horizon_s":policy_horizon}
    if policy_horizon!=HORIZON_S:
        reason="POLICY_HORIZON_MISMATCH"
    elif not quality["eligible"]:
        reason="INSUFFICIENT_OR_STALE_TELEMETRY"
    elif package is None:
        reason=reason or "MODEL_NOT_FOUND"
    if reason is None:
        try:
            import pandas as pd
            frame=pd.DataFrame([features],columns=list(FEATURES))
            probability=float(package["model"].predict_proba(frame)[0,1])
            if not isfinite(probability) or not 0<=probability<=1:
                raise ValueError("Invalid probability")
            threshold=float(package["threshold"])
            return {**base,"mode":"MODEL","model_version":package["model_version"],"probability":probability,
                    "threshold":threshold,"warning":probability>=threshold,"reason":"SYNTHETIC_MODEL_ADVISORY"}
        except Exception:
            reason="MODEL_INFERENCE_UNAVAILABLE"
    return {**base,"mode":"DETERMINISTIC","model_version":DETECTOR_VERSION,"probability":None,
            "threshold":None,"warning":observed,"reason":reason}
