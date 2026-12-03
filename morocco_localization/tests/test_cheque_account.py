"""Account for cheques to cash (CHW-110), created once per company when turned on."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from morocco_localization import cheque_account
from morocco_localization.cheque_account import DONE_KEY, SETTINGS, setup_company

TEST_MODE = "_Test Chèque ML"


class TestChequeAccount(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Mode of Payment", TEST_MODE):
			frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": TEST_MODE, "type": "Bank"}
			).insert()
		self.set_settings(
			cheque_account_enabled=1,
			cheque_account_name="_Test Chèques à encaisser",
			cheque_account_number="",
			cheque_mode_of_payment=TEST_MODE,
		)

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache(SETTINGS, SETTINGS)
		super().tearDown()

	def set_settings(self, **values):
		for field, value in values.items():
			frappe.db.set_single_value(SETTINGS, field, value)
		frappe.clear_document_cache(SETTINGS, SETTINGS)

	def make_company(self, name: str) -> str:
		abbr = "".join(word[0] for word in name.split()).upper()[:5]
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": name,
				"abbr": abbr,
				"default_currency": "MAD",
				"country": "Morocco",
				"chart_of_accounts": "Standard",
			}
		).insert(ignore_permissions=True)
		return name

	def cheque_account(self, company):
		return frappe.db.get_value(
			"Account", {"company": company, "account_name": "_Test Chèques à encaisser", "is_group": 0}
		)

	def mode_rows(self, company):
		mode = frappe.get_doc("Mode of Payment", TEST_MODE)
		return [row.default_account for row in mode.accounts if row.company == company]

	def test_new_company_gets_the_account(self):
		company = self.make_company("_Test Cheque Neuf SARL")
		account = self.cheque_account(company)
		self.assertTrue(account)
		row = frappe.db.get_value(
			"Account",
			account,
			["account_type", "parent_account", "account_category", "account_number"],
			as_dict=True,
		)
		self.assertEqual(row.account_type, "Bank")
		self.assertEqual(frappe.db.get_value("Account", row.parent_account, "account_type"), "Bank")
		cash = frappe.db.get_value("Company", company, "default_cash_account")
		self.assertEqual(row.account_category, frappe.db.get_value("Account", cash, "account_category"))
		self.assertIsNone(row.account_number)
		self.assertEqual(self.mode_rows(company), [account])

	def test_done_once_and_then_left_to_the_accountant(self):
		company = self.make_company("_Test Cheque Une Fois SARL")
		account = self.cheque_account(company)
		frappe.delete_doc(
			"Mode of Payment Account",
			frappe.db.get_value("Mode of Payment Account", {"parent": TEST_MODE, "company": company}),
			ignore_permissions=True,
		)
		# The accountant renames the account.
		frappe.db.set_value("Account", account, "account_name", "_Test Valeurs à encaisser")
		self.assertIsNone(setup_company(company))
		self.assertFalse(self.cheque_account(company))
		self.assertEqual(self.mode_rows(company), [])

	def test_off_does_nothing(self):
		self.set_settings(cheque_account_enabled=0)
		company = self.make_company("_Test Cheque Eteint SARL")
		self.assertFalse(self.cheque_account(company))
		self.assertFalse(frappe.db.get_default(DONE_KEY.format(company=company)))

	def test_number_used_and_taken_number_skipped(self):
		self.set_settings(cheque_account_number="5111")
		company = self.make_company("_Test Cheque Numero SARL")
		self.assertEqual(
			frappe.db.get_value("Account", self.cheque_account(company), "account_number"), "5111"
		)

		# Run again for the same company under another name: 5111 is taken, so no number.
		frappe.db.set_default(DONE_KEY.format(company=company), "")
		self.set_settings(cheque_account_name="_Test Chèques bis")
		second = setup_company(company)
		self.assertTrue(second)
		self.assertIsNone(frappe.db.get_value("Account", second, "account_number"))

	def test_received_cheques_get_their_own_mode(self):
		self.set_settings(cheque_mode_of_payment="")
		self.assertEqual(cheque_account.cheque_mode_of_payment(), cheque_account.RECEIVED_CHEQUE_MODE)
		self.assertTrue(frappe.db.exists("Mode of Payment", cheque_account.RECEIVED_CHEQUE_MODE))
		company = self.make_company("_Test Cheque Recu SARL")
		account = self.cheque_account(company)
		mode = frappe.get_doc("Mode of Payment", cheque_account.RECEIVED_CHEQUE_MODE)
		self.assertEqual([r.default_account for r in mode.accounts if r.company == company], [account])
		# ERPNext's own cheque mode, used for cheques written too, is not pointed at it.
		for name in ("Cheque", "Chèque"):
			if frappe.db.exists("Mode of Payment", name):
				rows = frappe.get_all(
					"Mode of Payment Account", {"parent": name, "company": company}, pluck="default_account"
				)
				self.assertNotIn(account, rows)

	def test_failure_never_stops_the_company_save(self):
		with patch.object(cheque_account, "setup_company", side_effect=RuntimeError("boom")):
			company = self.make_company("_Test Cheque Erreur SARL")
		self.assertTrue(frappe.db.exists("Company", company))
