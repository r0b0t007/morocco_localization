"""Expense Claim through Frappe HRMS with the Moroccan checks (CHW-379).

Runs only where HRMS is installed. Fictional data: an isolated company, employee, accounts and types.
"""

import unittest

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_years, flt, getdate, nowdate

HRMS = "hrms" in frappe.get_installed_apps()

COMPANY = "_Test EC Company"
ABBR = "TEC"
FUEL = "_Test EC Fuel"
TOLL = "_Test EC Toll"
SAVEPOINT = "test_expense_claim"


def _ensure_fiscal_year(company: str) -> None:
	today = getdate(nowdate())
	fiscal_year = frappe.db.get_value(
		"Fiscal Year", {"year_start_date": ("<=", today), "year_end_date": (">=", today)}, "name"
	)
	if not fiscal_year:
		frappe.get_doc(
			{
				"doctype": "Fiscal Year",
				"year": f"_Test EC FY {today.year}",
				"year_start_date": f"{today.year}-01-01",
				"year_end_date": f"{today.year}-12-31",
			}
		).insert(ignore_permissions=True)
		return
	# A fiscal year limited to some companies does not cover the test company: add it.
	fiscal_year_doc = frappe.get_doc("Fiscal Year", fiscal_year)
	companies = [row.company for row in fiscal_year_doc.companies]
	if companies and company not in companies:
		fiscal_year_doc.append("companies", {"company": company})
		fiscal_year_doc.save(ignore_permissions=True)


def _ensure_company() -> None:
	# A fresh site (CI) skips the setup wizard, so it lacks records that ERPNext expects when a
	# company is created (its default warehouses link to this type).
	if not frappe.db.exists("Warehouse Type", "Transit"):
		frappe.get_doc({"doctype": "Warehouse Type", "name": "Transit"}).insert(ignore_permissions=True)
	# Nor does it have Party Types; GL entries check the party account against this type.
	if not frappe.db.exists("Party Type", "Employee"):
		frappe.get_doc({"doctype": "Party Type", "party_type": "Employee", "account_type": "Payable"}).insert(
			ignore_permissions=True
		)
	if not frappe.db.exists("Company", COMPANY):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": COMPANY,
				"abbr": ABBR,
				"default_currency": frappe.db.get_value("Currency", "MAD", "name")
				or frappe.db.get_value("Currency", {"enabled": 1}, "name"),
				"country": frappe.db.get_value("Country", "Morocco", "name")
				or frappe.db.get_value("Country", {}, "name"),
			}
		).insert(ignore_permissions=True)
	_ensure_fiscal_year(COMPANY)


def _make_account(account_name: str, parent: str, account_type: str) -> str:
	name = f"{account_name} - {ABBR}"
	if not frappe.db.exists("Account", name):
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": account_name,
				"company": COMPANY,
				"parent_account": parent,
				"account_type": account_type,
			}
		).insert(ignore_permissions=True)
	return name


def _make_expense_type(expense_type: str, account: str) -> None:
	if frappe.db.exists("Expense Claim Type", expense_type):
		return
	frappe.get_doc(
		{
			"doctype": "Expense Claim Type",
			"expense_type": expense_type,
			"accounts": [{"company": COMPANY, "default_account": account}],
		}
	).insert(ignore_permissions=True)


def _make_employee() -> str:
	employee = frappe.db.get_value("Employee", {"first_name": "_Test EC Commercial"}, "name")
	if employee:
		return employee
	gender = frappe.db.get_value("Gender", {}, "name") or (
		frappe.get_doc({"doctype": "Gender", "gender": "_Test EC Gender"}).insert().name
	)
	return (
		frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "_Test EC Commercial",
				"company": COMPANY,
				"status": "Active",
				"gender": gender,
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-01-01",
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


@unittest.skipUnless(HRMS, "Frappe HRMS is not installed on this site")
class TestExpenseClaim(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_ensure_company()
		indirect = frappe.db.get_value(
			"Account", {"company": COMPANY, "root_type": "Expense", "is_group": 1}, "name", order_by="lft"
		)
		cls.fuel_account = _make_account("_Test EC Carburant", indirect, "Expense Account")
		cls.toll_account = _make_account("_Test EC Péage", indirect, "Expense Account")
		payable_parent = frappe.db.get_value(
			"Account",
			frappe.get_cached_value("Company", COMPANY, "default_payable_account"),
			"parent_account",
		)
		cls.payable_account = _make_account("_Test EC Personnel créditeur", payable_parent, "Payable")
		# The tenant sets this on the company; the form fills the claim's payable account from it.
		frappe.db.set_value("Company", COMPANY, "default_expense_claim_payable_account", cls.payable_account)
		cls.cash_account = frappe.get_cached_value("Company", COMPANY, "default_cash_account")
		_make_expense_type(FUEL, cls.fuel_account)
		_make_expense_type(TOLL, cls.toll_account)
		cls.employee = _make_employee()

	def setUp(self):
		super().setUp()
		frappe.db.savepoint(SAVEPOINT)

	def tearDown(self):
		frappe.db.rollback(save_point=SAVEPOINT)
		super().tearDown()

	def _claim(self, approval_status="Approved", fuel_date=None):
		from hrms.hr.doctype.expense_claim.expense_claim import (
			get_default_payable_account,
		)

		cost_center = frappe.get_cached_value("Company", COMPANY, "cost_center")
		# As the form does: payable account from the company, cost center on each line.
		return frappe.get_doc(
			{
				"doctype": "Expense Claim",
				"employee": self.employee,
				"company": COMPANY,
				"posting_date": nowdate(),
				"approval_status": approval_status,
				"payable_account": get_default_payable_account(COMPANY),
				"expenses": [
					{
						"expense_date": fuel_date or nowdate(),
						"expense_type": FUEL,
						"amount": 350.5,
						"sanctioned_amount": 350.5,
						"cost_center": cost_center,
					},
					{
						"expense_date": nowdate(),
						"expense_type": TOLL,
						"amount": 42,
						"sanctioned_amount": 42,
						"cost_center": cost_center,
					},
				],
			}
		)

	def _submitted_claim(self, approval_status="Approved"):
		claim = self._claim(approval_status).insert()
		claim.submit()
		return claim

	def _gl(self, voucher_type, voucher_no, is_cancelled=0):
		return frappe.get_all(
			"GL Entry",
			filters={"voucher_type": voucher_type, "voucher_no": voucher_no, "is_cancelled": is_cancelled},
			fields=["account", "debit", "credit", "party_type", "party"],
		)

	def assertBalanced(self, rows, precision):
		self.assertEqual(
			flt(sum(r.debit for r in rows), precision), flt(sum(r.credit for r in rows), precision)
		)

	def test_approved_claim_books_expenses_and_debt_to_employee(self):
		claim = self._submitted_claim()
		precision = claim.precision("grand_total")
		self.assertEqual(flt(claim.grand_total, precision), 392.5)
		self.assertEqual(claim.status, "Unpaid")

		rows = self._gl("Expense Claim", claim.name)
		self.assertBalanced(rows, precision)
		booked = {(r.account, flt(r.debit, precision), flt(r.credit, precision)) for r in rows}
		self.assertEqual(
			booked,
			{
				(self.fuel_account, 350.5, 0),
				(self.toll_account, 42, 0),
				(self.payable_account, 0, 392.5),
			},
		)
		owed = next(r for r in rows if r.account == self.payable_account)
		self.assertEqual((owed.party_type, owed.party), ("Employee", self.employee))

	def test_payment_reimburses_the_employee(self):
		from hrms.overrides.employee_payment_entry import get_payment_entry_for_employee

		claim = self._submitted_claim()
		precision = claim.precision("grand_total")
		payment = get_payment_entry_for_employee("Expense Claim", claim.name)
		payment.reference_no = "_Test EC"
		payment.reference_date = nowdate()
		payment.insert()
		payment.submit()

		rows = self._gl("Payment Entry", payment.name)
		self.assertBalanced(rows, precision)
		booked = {(r.account, flt(r.debit, precision), flt(r.credit, precision)) for r in rows}
		self.assertEqual(booked, {(self.payable_account, 392.5, 0), (self.cash_account, 0, 392.5)})
		settled = next(r for r in rows if r.account == self.payable_account)
		self.assertEqual((settled.party_type, settled.party), ("Employee", self.employee))

		claim.reload()
		self.assertEqual(claim.status, "Paid")
		self.assertEqual(flt(claim.total_amount_reimbursed, precision), 392.5)

	def test_cancelled_claim_reverses_its_entries(self):
		claim = self._submitted_claim()
		precision = claim.precision("grand_total")
		claim.cancel()
		self.assertEqual(self._gl("Expense Claim", claim.name), [])
		reversed_rows = self._gl("Expense Claim", claim.name, is_cancelled=1)
		for account in (self.fuel_account, self.toll_account, self.payable_account):
			net = sum(r.debit - r.credit for r in reversed_rows if r.account == account)
			self.assertEqual(flt(net, precision), 0, account)

	def test_rejected_claim_books_nothing(self):
		claim = self._submitted_claim(approval_status="Rejected")
		self.assertEqual(claim.status, "Rejected")
		self.assertEqual(self._gl("Expense Claim", claim.name), [])

	def test_tax_row_is_refused(self):
		claim = self._claim()
		claim.append(
			"taxes",
			{"account_head": self.fuel_account, "rate": 10, "description": "_Test EC TVA"},
		)
		with self.assertRaisesRegex(frappe.ValidationError, "ligne de taxe"):
			claim.insert()

	def test_hrms_default_account_is_refused(self):
		indirect = frappe.db.get_value("Account", self.fuel_account, "parent_account")
		default = _make_account("Expense Claims", indirect, "Expense Account")
		frappe.db.set_value(
			"Expense Claim Account", {"parent": FUEL, "company": COMPANY}, "default_account", default
		)
		with self.assertRaisesRegex(frappe.ValidationError, "HRMS crée par"):
			self._claim().insert()

	def test_expense_from_an_earlier_year_warns(self):
		frappe.clear_messages()
		self._claim(fuel_date=add_years(nowdate(), -1)).insert()
		messages = " ".join(str(m) for m in frappe.get_message_log())
		self.assertIn("exercice antérieur", messages)

	def test_expense_from_the_same_year_does_not_warn(self):
		frappe.clear_messages()
		self._claim().insert()
		messages = " ".join(str(m) for m in frappe.get_message_log())
		self.assertNotIn("exercice antérieur", messages)
