from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import get_datetime

from morocco_localization.numbering import (
	find_rule,
	give_back_last_rule_number,
	last_number_given,
	make_existing_rules_continuous,
	setup_document_naming_rules,
)

# Made-up rules on ToDo, a core doctype every site has: high-priority to-dos take one counter,
# low-priority ones another, the others keep ToDo's own naming. While this class runs, its
# uncommitted rules are in the shared rule cache: run it on a dev site only.
HIGH = "TSTH.YY..MM.-"
LOW = "TSTL.YY..MM.-"
RULES = [
	{
		"document_type": "ToDo",
		"prefix": HIGH,
		"prefix_digits": 3,
		"priority": 50,
		"conditions": [("priority", "=", "High")],
	},
	{
		"document_type": "ToDo",
		"prefix": LOW,
		"prefix_digits": 1,
		"priority": 40,
		"conditions": [("priority", "=", "Low")],
	},
]


@contextmanager
def freeze_time(when):
	"""Set the clock read by Frappe and ERPNext (YY and MM) when they name a document."""
	moment = get_datetime(when)
	with (
		patch("frappe.model.naming.now_datetime", return_value=moment),
		patch("erpnext.accounts.utils.now_datetime", return_value=moment),
	):
		yield


def clear_rule_cache():
	frappe.cache_manager.clear_doctype_map("Document Naming Rule", "ToDo")


def todo(priority="High"):
	return frappe.get_doc({"doctype": "ToDo", "description": "Test", "priority": priority}).insert()


def counter(prefix):
	return frappe.db.get_value("Document Naming Rule", {"prefix": prefix}, "counter")


class TestNumbering(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		# Registered before the base class's rollback, so it runs after it: the rules created here
		# are rolled back, and the cached list of ToDo rules must not keep pointing at them.
		cls.addClassCleanup(clear_rule_cache)
		super().setUpClass()
		setup_document_naming_rules(RULES)

	def test_setup_is_idempotent(self):
		setup_document_naming_rules(RULES)
		for spec in RULES:
			self.assertEqual(
				frappe.db.count("Document Naming Rule", {"document_type": "ToDo", "prefix": spec["prefix"]}),
				1,
			)

	def test_setup_keeps_a_rule_whose_prefix_changed(self):
		rule = find_rule("ToDo", [("priority", "=", "Low")])
		frappe.db.set_value("Document Naming Rule", rule, "prefix", "TSTX.YY..MM.-")
		self.addCleanup(frappe.db.set_value, "Document Naming Rule", rule, "prefix", LOW)
		setup_document_naming_rules(RULES)
		self.assertFalse(frappe.db.exists("Document Naming Rule", {"prefix": LOW}))
		self.assertEqual(find_rule("ToDo", [("priority", "=", "Low")]), rule)

	def test_deleting_the_last_draft_gives_its_number_back(self):
		todo()
		last = todo()
		before = counter(HIGH)
		last.delete()
		self.assertEqual(counter(HIGH), before - 1)
		self.assertEqual(todo().name, last.name)

	def test_deleting_an_earlier_draft_keeps_the_counter(self):
		first = todo()
		todo()
		before = counter(HIGH)
		first.delete()
		self.assertEqual(counter(HIGH), before)

	def test_only_the_rule_that_numbered_the_document_moves(self):
		high = todo("High")
		low = todo("Low")
		before = counter(HIGH), counter(LOW)
		low.delete()
		self.assertEqual((counter(HIGH), counter(LOW)), (before[0], before[1] - 1))
		high.delete()
		self.assertEqual(counter(HIGH), before[0] - 1)

	def test_draft_changed_since_it_was_named_still_gives_its_number_back(self):
		last = todo("High")
		before = counter(HIGH)
		last.priority = "Medium"
		last.save()
		last.delete()
		self.assertEqual(counter(HIGH), before - 1)

	def test_draft_deleted_in_another_month_gives_its_number_back(self):
		with freeze_time("2031-11-30 18:00:00"):
			last = todo()
		self.assertTrue(last.name.startswith("TSTH3111-"))
		before = counter(HIGH)
		with freeze_time("2031-12-01 08:00:00"):
			last.delete()
		self.assertEqual(counter(HIGH), before - 1)

	def test_document_named_without_a_rule_changes_nothing(self):
		before = counter(HIGH), counter(LOW)
		todo("Medium").delete()
		self.assertEqual((counter(HIGH), counter(LOW)), before)

	def test_cancelled_document_keeps_its_number(self):
		last = todo()
		before = counter(HIGH)
		last.docstatus = 2
		give_back_last_rule_number(last)
		self.assertEqual(counter(HIGH), before)

	def test_counter_runs_on_from_a_month_to_the_next(self):
		"""Frappe 16.68 and later restart at 1 for each new prefix."""
		frappe.db.set_value("Document Naming Rule", {"prefix": HIGH}, "counter", 41)
		with freeze_time("2031-11-30 18:00:00"):
			self.assertEqual(todo().name, "TSTH3111-042")
		with freeze_time("2031-12-01 08:00:00"):
			self.assertEqual(todo().name, "TSTH3112-043")
		self.assertEqual(counter(HIGH), 43)

	def test_unticked_rule_is_left_to_frappe(self):
		rule = find_rule("ToDo", [("priority", "=", "Low")])
		frappe.db.set_value("Document Naming Rule", rule, "compteur_continu", 0)
		self.addCleanup(frappe.db.set_value, "Document Naming Rule", rule, "compteur_continu", 1)
		with patch(
			"frappe.core.doctype.document_naming_rule.document_naming_rule.DocumentNamingRule.apply"
		) as core:
			todo("Low")
			core.assert_called_once()
			todo("High")
			core.assert_called_once()

	def test_existing_rules_continue_after_the_highest_number_given(self):
		rule = find_rule("ToDo", [("priority", "=", "Low")])
		frappe.db.set_value("Document Naming Rule", rule, "counter", 11)
		with freeze_time("2031-11-15 08:00:00"):
			self.assertEqual(todo("Low").name, "TSTL3111-12")
		# as on a site where Frappe 16.68 numbered without the rule's counter
		frappe.db.set_value("Document Naming Rule", rule, {"counter": 3, "compteur_continu": 0})
		high = counter(HIGH) + 500
		frappe.db.set_value("Document Naming Rule", {"prefix": HIGH}, "counter", high)

		make_existing_rules_continuous()
		with freeze_time("2031-12-15 08:00:00"):
			self.assertEqual(todo("Low").name, "TSTL3112-13")
		# a counter already ahead is never lowered
		self.assertEqual(counter(HIGH), high)

	def test_counter_can_be_set_in_the_form(self):
		field = frappe.get_meta("Document Naming Rule").get_field("counter")
		self.assertFalse(field.hidden)
		self.assertFalse(field.read_only)

	def test_ticking_the_box_continues_after_the_numbers_given(self):
		rule = frappe.get_doc("Document Naming Rule", find_rule("ToDo", [("priority", "=", "Low")]))
		rule.db_set({"compteur_continu": 1, "counter": 70})
		with freeze_time("2032-01-15 08:00:00"):
			self.assertEqual(todo("Low").name, "TSTL3201-71")
		rule.db_set({"compteur_continu": 0, "counter": 0})
		rule.reload()
		rule.compteur_continu = 1
		rule.save()
		self.assertEqual(rule.counter, 71)
		with freeze_time("2032-02-15 08:00:00"):
			self.assertEqual(todo("Low").name, "TSTL3202-72")

	def test_unticking_the_box_repeats_no_number(self):
		rule = frappe.get_doc("Document Naming Rule", find_rule("ToDo", [("priority", "=", "Low")]))
		self.addCleanup(rule.db_set, "compteur_continu", 1)
		rule.db_set({"compteur_continu": 1, "counter": 80})
		with freeze_time("2032-03-15 08:00:00"):
			self.assertEqual(todo("Low").name, "TSTL3203-81")
			rule.reload()
			rule.compteur_continu = 0
			rule.save()
			self.assertEqual(todo("Low").name, "TSTL3203-82")

	def test_a_field_ending_in_digits_is_not_read_as_the_number(self):
		name = "TSTF-C2600007"
		frappe.get_doc({"doctype": "ToDo", "description": "Test", "name": name}).insert(set_name=name)
		rule = frappe.new_doc(
			"Document Naming Rule", document_type="ToDo", prefix="TSTF-.reference_name.", prefix_digits=5
		)
		self.assertEqual(last_number_given(rule), 7)
