"""Legal identifiers (CHW-103). Fictional customers, rolled back after each test."""

import frappe
from frappe.tests import IntegrationTestCase

from morocco_localization.legal_identifiers import copy_customer_identifiers, validate_ice

SAVEPOINT = "test_legal_identifiers"


class TestLegalIdentifiers(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.savepoint(SAVEPOINT)

	def tearDown(self):
		frappe.db.rollback(save_point=SAVEPOINT)
		super().tearDown()

	def customer(self, ice):
		return frappe.get_doc(
			{"doctype": "Customer", "customer_name": "_Test LI Customer", "ice": ice}
		).insert(ignore_permissions=True)

	def test_fields_exist(self):
		for doctype in ("Company", "Customer", "Supplier"):
			with self.subTest(doctype=doctype):
				self.assertTrue(frappe.get_meta(doctype).has_field("ice"))
				self.assertTrue(frappe.get_meta(doctype).has_field("identifiant_fiscal"))
		for field in (
			"registre_commerce",
			"taxe_professionnelle",
			"cnss",
			"forme_juridique",
			"capital_social",
		):
			self.assertTrue(frappe.get_meta("Company").has_field(field), field)
		self.assertTrue(frappe.get_meta("Sales Invoice").get_field("ice_client").read_only)

	def test_ice_has_fifteen_digits(self):
		self.assertEqual(self.customer("001 234 567.000-089").ice, "001234567000089")

	def test_invalid_ice_is_refused(self):
		for ice in ("12345", "0012345670000890", "00123456700008A"):
			with self.subTest(ice=ice), self.assertRaises(frappe.ValidationError):
				self.customer(ice)

	def test_empty_ice_is_allowed(self):
		self.assertFalse(self.customer("").ice)

	def warned(self):
		return "ICE déjà utilisé" in " ".join(str(m) for m in frappe.get_message_log())

	def test_a_shared_ice_warns_without_refusing(self):
		first = self.customer("001234567000089")
		frappe.clear_messages()
		second = frappe.get_doc(
			{"doctype": "Customer", "customer_name": "_Test LI Customer 2", "ice": "001234567000089"}
		).insert(ignore_permissions=True)
		self.assertEqual(second.ice, "001234567000089")
		self.assertTrue(self.warned())
		self.assertIn(first.name, " ".join(str(m) for m in frappe.get_message_log()))
		# Saved again with the same ICE: no new warning.
		frappe.clear_messages()
		second.save(ignore_permissions=True)
		self.assertFalse(self.warned())

	def test_an_ice_changed_to_one_in_use_warns(self):
		self.customer("001234567000089")
		other = frappe.get_doc(
			{"doctype": "Customer", "customer_name": "_Test LI Customer 2", "ice": "009876543000021"}
		).insert(ignore_permissions=True)
		frappe.clear_messages()
		other.ice = "001234567000089"
		other.save(ignore_permissions=True)
		self.assertTrue(self.warned())

	def test_a_unique_ice_or_an_import_does_not_warn(self):
		self.customer("001234567000089")
		frappe.clear_messages()
		frappe.get_doc(
			{"doctype": "Customer", "customer_name": "_Test LI Customer 2", "ice": "009876543000021"}
		).insert(ignore_permissions=True)
		self.assertFalse(self.warned())
		frappe.flags.in_import = True
		try:
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": "_Test LI Customer 3",
					"customer_type": "Company",  # an import sets no defaults
					"ice": "001234567000089",
				}
			).insert(ignore_permissions=True)
		finally:
			frappe.flags.in_import = False
		self.assertFalse(self.warned())

	def test_suppliers_are_compared_with_suppliers(self):
		self.customer("001234567000089")
		frappe.clear_messages()
		supplier = frappe.new_doc("Supplier")
		supplier.supplier_name = "_Test LI Supplier"
		supplier.ice = "001234567000089"
		validate_ice(supplier)
		self.assertFalse(self.warned())  # the same company may be a customer and a supplier

	def test_the_identifiers_are_hidden_for_individuals(self):
		meta = frappe.get_meta("Customer")
		for field in ("ice", "identifiant_fiscal", "registre_commerce"):
			self.assertEqual(
				meta.get_field(field).depends_on, "eval:doc.customer_type != 'Individual'", field
			)

	def test_an_individual_ice_is_cleaned_not_checked(self):
		# Its form hides the ICE: an old wrong one must not stop a save that cannot correct it.
		doc = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "_Test LI Individual",
				"customer_type": "Individual",
				"ice": "123 45",
			}
		).insert(ignore_permissions=True)
		self.assertEqual(doc.ice, "12345")
		# Its type changed, the ICE shows again and is checked.
		doc.customer_type = "Company"
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)
		# A partnership (SNC, SCS) has an ICE, checked as a company's.
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": "_Test LI Partnership",
					"customer_type": "Partnership",
					"ice": "12345",
				}
			).insert(ignore_permissions=True)

	def test_an_individual_back_to_company_is_compared(self):
		self.customer("001234567000089")
		other = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "_Test LI Individual",
				"customer_type": "Individual",
				"ice": "001234567000089",
			}
		).insert(ignore_permissions=True)
		frappe.clear_messages()
		other.customer_type = "Company"
		other.save(ignore_permissions=True)
		self.assertTrue(self.warned())
		# Between two types with identifiers, nothing changes: no new warning.
		frappe.clear_messages()
		other.customer_type = "Partnership"
		other.save(ignore_permissions=True)
		self.assertFalse(self.warned())
		# An individual's ICE is not shown to others as a match: its form hides it.
		frappe.db.set_value("Customer", other.name, "customer_type", "Individual")
		frappe.clear_messages()
		frappe.get_doc(
			{"doctype": "Customer", "customer_name": "_Test LI Customer 3", "ice": "001234567000089"}
		).insert(ignore_permissions=True)
		self.assertTrue(self.warned())  # the first customer
		self.assertNotIn(other.name, " ".join(str(m) for m in frappe.get_message_log()))

	def test_an_individual_gives_its_invoices_no_identifiers(self):
		identifiers = ("001234567000089", "IF 1", "RC 1")
		doc = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "_Test LI Client",
				"ice": identifiers[0],
				"identifiant_fiscal": identifiers[1],
				"registre_commerce": identifiers[2],
			}
		).insert(ignore_permissions=True)
		invoice = frappe.new_doc("Sales Invoice")
		invoice.customer = doc.name
		for customer_type, expected in (
			("Company", identifiers),
			("Partnership", identifiers),
			("Individual", (None, None, None)),
		):
			with self.subTest(customer_type=customer_type):
				frappe.db.set_value("Customer", doc.name, "customer_type", customer_type)
				copy_customer_identifiers(invoice)
				self.assertEqual(
					(invoice.ice_client, invoice.identifiant_fiscal_client, invoice.registre_commerce_client),
					expected,
				)
		# Kept on the record, for a change of type back.
		self.assertEqual(frappe.db.get_value("Customer", doc.name, "ice"), identifiers[0])

	def test_company_and_supplier_ice(self):
		for doctype in ("Company", "Supplier"):
			with self.subTest(doctype=doctype):
				doc = frappe.new_doc(doctype)
				doc.ice = "001 234 567 000 089"
				validate_ice(doc)
				self.assertEqual(doc.ice, "001234567000089")
				doc.ice = "<b>12</b>"
				with self.assertRaises(frappe.ValidationError):
					validate_ice(doc)
				self.assertIn(
					"morocco_localization.legal_identifiers.validate_ice",
					frappe.get_hooks("doc_events")[doctype]["validate"],
				)
