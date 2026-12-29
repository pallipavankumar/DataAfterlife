"""Regenerate the offline example using actual introspection of an empty SQLite schema."""
import json
import sqlite3
from contextlib import closing

from app.config import ROOT
from app.discovery import sqlite_catalog

DDL = """
CREATE TABLE customers (
  customer_id INTEGER PRIMARY KEY NOT NULL, display_name TEXT NOT NULL, joined_at TIMESTAMP
);
CREATE TABLE warehouses (
  warehouse_id INTEGER PRIMARY KEY NOT NULL, city TEXT NOT NULL
);
CREATE TABLE products (
  sku TEXT PRIMARY KEY NOT NULL, label TEXT NOT NULL, price_minor INTEGER NOT NULL
);
CREATE TABLE orders (
  order_id INTEGER PRIMARY KEY NOT NULL,
  customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
  warehouse_id INTEGER NOT NULL REFERENCES warehouses(warehouse_id),
  placed_at TIMESTAMP NOT NULL, status TEXT NOT NULL, amount_minor INTEGER NOT NULL
);
CREATE TABLE order_items (
  order_id INTEGER NOT NULL REFERENCES orders(order_id),
  sku TEXT NOT NULL REFERENCES products(sku),
  quantity INTEGER NOT NULL, PRIMARY KEY(order_id, sku)
);
CREATE TABLE payments (
  payment_id INTEGER PRIMARY KEY NOT NULL, order_id INTEGER NOT NULL REFERENCES orders(order_id),
  amount_minor INTEGER NOT NULL, status TEXT NOT NULL
);
CREATE TABLE refunds (
  refund_id INTEGER PRIMARY KEY NOT NULL, payment_id INTEGER NOT NULL REFERENCES payments(payment_id),
  amount_minor INTEGER NOT NULL
);
CREATE TABLE shipments (
  shipment_id INTEGER PRIMARY KEY NOT NULL, order_id INTEGER NOT NULL REFERENCES orders(order_id),
  tracking_code TEXT
);
CREATE TABLE returns (
  return_id INTEGER PRIMARY KEY NOT NULL, order_id INTEGER NOT NULL, sku TEXT NOT NULL,
  FOREIGN KEY(order_id,sku) REFERENCES order_items(order_id,sku)
);
"""


def example():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(DDL)
        catalog = sqlite_catalog(db)
        catalog.pop("captured_at")
        return catalog


if __name__ == "__main__":
    (ROOT / "frontend/src/schema-example.json").write_text(
        json.dumps(example(), indent=2)+"\n", encoding="utf8")

