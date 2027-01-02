"""Exercise CSV mapping and failure paths without PostgreSQL."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from migration.odoo import run


class OdooTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def test_rejects_invalid_duplicate_and_unresolved_ids(self):
        for row in [("bad ID", ""), ("nool.customer_1", ""), ("nool.so_1", "nool.customer_2")]:
            with self.subTest(row=row):
                run.write(self.folder / "example.csv", ["id", "partner_id/id"],
                          [("nool.customer_1", ""), row])
                with self.assertRaises(ValueError):
                    run.read_back(self.folder, [("example.csv", "example", 2)])

    def test_pending_batches(self):
        def records(db, sql):
            if "FROM odoo_ready.sales_orders" not in sql and "FROM odoo_ready.purchase_orders" not in sql:
                return []
            if "purchase_orders" in sql:
                key = "textile" if "IS NOT NULL" in sql else "purchase"
            else:
                key = "field" if "EXCEL" in sql else "sale"
            if "SELECT l.*" in sql:
                return [dict(external_id=key + "_line", order_xid=key, product_xid="p",
                             price_unit=1, quantity=1)]
            return [dict(external_id=key, name=key, partner_xid="c", order_date="2025-01-01 12:00:00",
                         client_order_ref="ticket", partner_ref="ref" if key == "textile" else None)]

        with patch.object(run, "query", records), patch.object(run, "SALES_TAX", "account.test"):
            run.export(None, self.folder)
        self.assertEqual(list(self.folder.glob("*.csv")), [])
        for name, key, tax in [("07_purchase_orders", "purchase", ""),
                               ("08_sales_orders", "sale", "account.test"), ("09_field_sales", "field", "account.test")]:
            path = self.folder / "pending_approval" / f"{name}_part01.csv"
            with path.open() as f:
                row, = csv.DictReader(f)
            self.assertEqual((row["id"], row["order_line/tax_ids/id"]), (key, tax))


    def test_profile_and_file_gates(self):
        import json
        from migration.odoo import approvals
        profile = approvals.load_profile()
        self.assertEqual(approvals.destination("01_partner_tags"), "approved")
        self.assertEqual(approvals.destination("11_opening_stock"), "pending_approval")
        with self.assertRaises(ValueError):
            approvals.destination("07_textile_part01")
        with self.assertRaises(ValueError):
            approvals.verify_stock([], profile)
        profile["decisions"]["D8"]["status"] = "APPROVED"
        path = self.folder / "changed.json"
        path.write_text(json.dumps(profile))
        with self.assertRaises(ValueError):
            approvals.load_profile(path)
