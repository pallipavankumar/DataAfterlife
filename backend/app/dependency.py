"""Graph-aware blast radius. This module is pure: no database mutations."""
from dataclasses import dataclass
from uuid import UUID, uuid5
import networkx as nx

GRAPH_VERSION = "checkout-dag-v1"
CHECKOUT_NODES = {
    "CREATE_ORDER": "order",
    "RESERVE_STOCK": "inventory",
    "CAPTURE_PAYMENT": "payment",
    "CONFIRM_ORDER": "order",
    "COMMIT_STOCK": "inventory",
}
CHECKOUT_EDGES = tuple(zip(tuple(CHECKOUT_NODES)[:-1], tuple(CHECKOUT_NODES)[1:]))


class InvalidGraph(ValueError):
    pass


@dataclass(frozen=True)
class DependencyGraph:
    services: dict[str, str]
    edges: tuple[tuple[str, str], ...]

    def __post_init__(self):
        if not self.services or any(not name or not service for name, service in self.services.items()):
            raise InvalidGraph("Workflow graph must contain named nodes and services.")
        if any(a not in self.services or b not in self.services for a, b in self.edges):
            raise InvalidGraph("Graph edge refers to an unknown node.")
        graph = nx.DiGraph()
        graph.add_nodes_from(self.services)
        graph.add_edges_from(self.edges)
        if not nx.is_directed_acyclic_graph(graph):
            raise InvalidGraph("Workflow dependency graph contains a cycle.")

    def _graph(self):
        graph = nx.DiGraph()
        graph.add_nodes_from(self.services)
        graph.add_edges_from(self.edges)
        return graph

    def order(self) -> list[str]:
        return list(nx.topological_sort(self._graph()))

    def affected(self, failed_step: str) -> list[str]:
        if failed_step not in self.services:
            raise InvalidGraph("Failed step is not present in the graph.")
        reachable = nx.descendants(self._graph(), failed_step) | {failed_step}
        return [step for step in self.order() if step in reachable]

    def reverse_candidates(self, completed: set[str]) -> list[str]:
        if not completed <= set(self.services):
            raise InvalidGraph("Completed state refers to an unknown node.")
        return [step for step in reversed(self.order()) if step in completed]


CHECKOUT_GRAPH = DependencyGraph(CHECKOUT_NODES, CHECKOUT_EDGES)


def _record(saga_id: UUID, frozen: dict, action: str) -> dict:
    service = CHECKOUT_NODES[action]
    if service == "order":
        return {"service": service, "record_type": "order", "record_id": frozen["order_id"]}
    if service == "inventory":
        return {"service": service, "record_type": "reservation",
                "record_id": str(uuid5(saga_id, f"reservation:{frozen['sku']}")), "sku": frozen["sku"]}
    return {"service": service, "record_type": "mock_payment",
            "record_id": str(uuid5(saga_id, "mock-payment"))}


def analyze_checkout(saga_id: UUID, frozen: dict, states: dict[str, str], failed_step: str | None) -> dict:
    if set(states) != set(CHECKOUT_NODES):
        raise InvalidGraph("Persisted workflow steps do not match the checkout DAG.")
    if failed_step == "VERIFY_CHECKOUT":
        affected = CHECKOUT_GRAPH.order()
        scope = "verification_cross_store_conservative"
    elif failed_step is None:
        affected, scope = [], "overview"
    else:
        affected, scope = CHECKOUT_GRAPH.affected(failed_step), "reachable_descendants"
    reverse = CHECKOUT_GRAPH.reverse_candidates({name for name, state in states.items() if state == "SUCCEEDED"})
    nodes = []
    for step in CHECKOUT_GRAPH.order():
        record = _record(saga_id, frozen, step)
        nodes.append({"id": step, "service": CHECKOUT_NODES[step],
                      "state": states[step], "affected": step in affected,
                      "record": {**record, "evidence": "step_acknowledged" if states[step] == "SUCCEEDED"
                                 else "expected_identity_only"}})
    linked = {}
    for node in nodes:
        if node["affected"]:
            ref = node["record"]
            key = (ref["service"], ref["record_id"])
            if key not in linked:
                linked[key] = ref.copy()
            elif ref["evidence"] == "step_acknowledged":
                linked[key]["evidence"] = "step_acknowledged"
    return {
        "graph_version": GRAPH_VERSION, "failed_step": failed_step, "scope": scope,
        "nodes": nodes, "edges": [{"source": a, "target": b} for a, b in CHECKOUT_EDGES],
        "topological_order": CHECKOUT_GRAPH.order(), "affected_steps": affected,
        "affected_count": len(affected), "total_steps": len(nodes),
        "affected_fraction": len(affected) / len(nodes),
        "reverse_completed_candidates": reverse,
        "affected_record_refs": list(linked.values()),
        "candidate_note": "Reverse completed steps are analysis only; they do not authorize compensation.",
    }
