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
		# A new company makes its warehouses; ERPNext's setup wizard creates this type, a CI site has none.
		if not frappe.db.exists("Warehouse Type", "Transit"):
			frappe.get_doc({"doctype": "Warehouse Type", "name": "Transit"}).insert(ignore_permissions=True)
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

	def make_company(self, name: str, bank: bool = True) -> str:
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
		if bank:
			self.add_bank_account(name)
		return name

	def add_bank_account(self, company: str) -> str:
		"""The company's own bank account, set as its default; saving the company runs the setup."""
		group = frappe.db.get_value(
			"Account", {"company": company, "is_group": 1, "account_type": "Bank"}, "name"
		)
		account = (
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": "_Test Banque",
					"account_type": "Bank",
					"parent_account": group,
					"company": company,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
		doc = frappe.get_doc("Company", company)
		doc.default_bank_account = account
		doc.save(ignore_permissions=True)
		return account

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

	def test_waits_for_the_company_bank_account(self):
		# Alone, the cheques account would be ERPNext's pick for every bank payment of the company.
		company = self.make_company("_Test Cheque Sans Banque SARL", bank=False)
		self.assertFalse(self.cheque_account(company))
		self.assertFalse(frappe.db.get_default(DONE_KEY.format(company=company)))
		self.add_bank_account(company)
		self.assertTrue(self.cheque_account(company))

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

	def test_number_used_then_found_again_by_number(self):
		self.set_settings(cheque_account_number="5111")
		company = self.make_company("_Test Cheque Numero SARL")
		account = self.cheque_account(company)
		self.assertEqual(frappe.db.get_value("Account", account, "account_number"), "5111")

		# Run again under another name: the account with the number is found, no second one.
		frappe.db.set_default(DONE_KEY.format(company=company), "")
		self.set_settings(cheque_account_name="_Test Chèques bis")
		self.assertEqual(setup_company(company), account)
		self.assertFalse(
			frappe.db.exists("Account", {"company": company, "account_name": "_Test Chèques bis"})
		)

	def test_number_taken_by_a_group_is_not_reused(self):
		self.set_settings(cheque_account_enabled=0)
		company = self.make_company("_Test Cheque Pris SARL")
		bank_group = cheque_account.cheque_account_parent(company)
		frappe.db.set_value("Account", bank_group, "account_number", "5141")
		self.set_settings(cheque_account_enabled=1, cheque_account_number="5141")
		account = setup_company(company)
		self.assertTrue(account)
		self.assertIsNone(frappe.db.get_value("Account", account, "account_number"))

	def test_failure_is_rolled_back_with_the_company_kept(self):
		# The account is inserted, then the mode of payment cannot be loaded: nothing is kept.
		with patch.object(cheque_account, "cheque_mode_of_payment", return_value="_Test Mode Absent"):
			company = self.make_company("_Test Cheque Moitie SARL")
		self.assertTrue(frappe.db.exists("Company", company))
		self.assertFalse(self.cheque_account(company))
		self.assertFalse(frappe.db.get_default(DONE_KEY.format(company=company)))

	def test_existing_numbered_account_is_used(self):
		company = self.make_company("_Test Cheque Plan SARL")
		abbr = frappe.db.get_value("Company", company, "abbr")
		bank_group = cheque_account.cheque_account_parent(company)
		root = frappe.db.get_value("Account", bank_group, "parent_account")
		group = (
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": "_Test Valeurs",
					"account_number": "511",
					"is_group": 1,
					"parent_account": root,
					"company": company,
				}
			)
			.insert()
			.name
		)
		existing = (
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": "_Test Portefeuille",
					"account_number": "51111",
					"account_type": "Bank",
					"parent_account": group,
					"company": company,
				}
			)
			.insert()
			.name
		)
		self.set_settings(cheque_account_number="51111", cheque_account_name="_Test Autre nom")
		frappe.db.set_default(DONE_KEY.format(company=company), "")
		self.assertEqual(setup_company(company), existing)
		self.assertFalse(frappe.db.exists("Account", {"company": company, "account_name": "_Test Autre nom"}))
		self.assertTrue(abbr)

	def test_new_numbered_account_goes_in_the_numbered_group(self):
		self.set_settings(cheque_account_enabled=0)
		company = self.make_company("_Test Cheque Groupe SARL")
		bank_group = cheque_account.cheque_account_parent(company)
		root = frappe.db.get_value("Account", bank_group, "parent_account")
		group = (
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": "_Test Valeurs",
					"account_number": "511",
					"is_group": 1,
					"parent_account": root,
					"company": company,
				}
			)
			.insert()
			.name
		)
		self.set_settings(cheque_account_enabled=1, cheque_account_number="51111")
		account = setup_company(company)
		self.assertEqual(frappe.db.get_value("Account", account, "parent_account"), group)
		self.assertEqual(frappe.db.get_value("Account", account, "account_number"), "51111")

	def test_mode_already_pointing_elsewhere_is_left_and_logged(self):
		self.set_settings(cheque_account_enabled=0)
		company = self.make_company("_Test Cheque Deja SARL")
		cash = frappe.db.get_value("Company", company, "default_cash_account")
		mode = frappe.get_doc("Mode of Payment", TEST_MODE)
		mode.append("accounts", {"company": company, "default_account": cash})
		mode.save()
		self.set_settings(cheque_account_enabled=1)
		before = frappe.db.count("Error Log")
		account = setup_company(company)
		self.assertTrue(account)
		self.assertEqual(self.mode_rows(company), [cash])
		self.assertEqual(frappe.db.count("Error Log"), before + 1)

	def test_received_cheques_get_their_own_mode(self):
		self.set_settings(cheque_mode_of_payment="")
		frappe.delete_doc_if_exists("Mode of Payment", cheque_account.RECEIVED_CHEQUE_MODE, force=True)
		self.assertEqual(cheque_account.cheque_mode_of_payment(), cheque_account.RECEIVED_CHEQUE_MODE)
		self.assertTrue(frappe.db.exists("Mode of Payment", cheque_account.RECEIVED_CHEQUE_MODE))
		# A disabled mode of payment is refused on every payment.
		self.assertEqual(
			frappe.db.get_value("Mode of Payment", cheque_account.RECEIVED_CHEQUE_MODE, "enabled"), 1
		)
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
