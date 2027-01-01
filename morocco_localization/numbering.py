"""Document Naming Rules for continuous document numbers (CHW-109).

Moroccan invoices, credit notes included, must be numbered in one continuous sequence. A tenant
app that numbers documents with Document Naming Rules sets them up with
`setup_document_naming_rules`, and this app keeps their sequences free of gaps where Frappe can:

- Frappe gives a naming series number back when the last document of that series is deleted, but
  it never does so for a naming rule. `give_back_last_rule_number` (on_trash, every doctype) does
  the same for a rule: deleting the draft that holds a rule's last number lowers its counter, so
  the next document takes that number again.
- Since 16.68 Frappe counts a rule's documents per resolved prefix and ignores the rule's counter:
  with the month in the prefix, numbers restart each month. A rule with « Compteur continu »
  (compteur_continu) keeps the single counter it had before (`ContinuousCounter`). The rules set up
  here have it; a rule made in Desk follows Frappe unless the box is ticked.
- The rule is found from the document's name, not from its fields: a draft's fields may have
  changed since a rule named it.
- Only rules with « Compteur continu » give numbers back: the others do not use the rule's counter.
- Only drafts give their number back. A submitted then cancelled document keeps its number: it
  was issued. Deleting a draft that is not the last still leaves a hole, as with a naming series.
"""

import re

import frappe
from frappe.model import log_types
from frappe.model.document import DOCTYPES_FOR_DOCTYPE
from frappe.model.naming import is_autoincremented, parse_naming_series
from frappe.utils import cint, evaluate_filters

# Kept in line with frappe.model.naming.set_naming_from_document_naming_rule, which never applies
# rules to these doctypes and lists the rules with the same filters and order (same cache key).
IGNORED_DOCTYPES = {*log_types, *DOCTYPES_FOR_DOCTYPE, "DefaultValue", "Patch Log"}

# Date parts of a prefix and their width (frappe.model.naming.parse_naming_series).
DATE_PARTS = {"YY": 2, "MM": 2, "DD": 2, "YYYY": 4, "JJJ": 3, "WW": 2}


class ContinuousCounter:
	"""Extends Document Naming Rule: one counter for every prefix the rule gives."""

	def apply(self, doc) -> None:
		if not cint(self.get("compteur_continu")):
			return super().apply(doc)
		if self.conditions and not evaluate_filters(
			doc, [(self.document_type, d.field, d.condition, d.value) for d in self.conditions]
		):
			return
		prefix = parse_naming_series(self.prefix, doc=doc)
		# Locked until the end of the transaction: two users never get the same number.
		counter = cint(frappe.db.get_value(self.doctype, self.name, "counter", for_update=True)) + 1
		doc.name = prefix + "%0*d" % (self.prefix_digits, counter)
		frappe.db.set_value(self.doctype, self.name, "counter", counter)


def setup_document_naming_rules(rules) -> None:
	"""Create each rule that does not exist yet. Never changes an existing rule or its counter.

	`rules`: dicts with document_type, prefix, prefix_digits, and optional priority and
	conditions ((field, condition, value) tuples). A rule exists when one has the same document type
	and the same conditions, whatever its prefix, so a prefix changed later in Desk is kept and no
	second rule competes with it.
	"""
	for spec in rules:
		conditions = [
			(field, condition, str(value)) for field, condition, value in spec.get("conditions", ())
		]
		if find_rule(spec["document_type"], conditions):
			continue
		frappe.get_doc(
			{
				"doctype": "Document Naming Rule",
				"document_type": spec["document_type"],
				"prefix": spec["prefix"],
				"prefix_digits": spec["prefix_digits"],
				"priority": spec.get("priority", 1),
				"compteur_continu": 1,
				"conditions": [
					{"field": field, "condition": condition, "value": value}
					for field, condition, value in conditions
				],
			}
		).insert(ignore_permissions=True)


def find_rule(document_type, conditions) -> str | None:
	"""Name of the rule (disabled or not) for this document type with exactly these conditions."""
	wanted = sorted((field, condition, str(value)) for field, condition, value in conditions)
	for name in frappe.get_all(
		"Document Naming Rule", filters={"document_type": document_type}, pluck="name"
	):
		rule = frappe.get_doc("Document Naming Rule", name)
		if sorted((c.field, c.condition, c.value) for c in rule.conditions) == wanted:
			return name
	return None


def give_back_last_rule_number(doc, method=None) -> None:
	"""On deleting a draft that holds a naming rule's last number, lower the rule's counter."""
	if doc.docstatus != 0 or doc.doctype in IGNORED_DOCTYPES or not isinstance(doc.name, str):
		return
	# Frappe names these without rules (frappe.model.naming.set_new_name).
	if doc.get("amended_from") or doc.meta.autoname == "UUID" or is_autoincremented(doc.doctype):
		return
	rules = frappe.cache_manager.get_doctype_map(
		"Document Naming Rule",
		doc.doctype,
		filters={"document_type": doc.doctype, "disabled": 0},
		order_by="priority desc",
	)
	matches = []
	for d in rules:
		rule = frappe.get_cached_doc("Document Naming Rule", d.name)
		number = number_in_name(rule, doc)
		if number is not None:
			matches.append((rule, number))
	# A name that more than one rule could have made is left alone: lowering the wrong counter
	# would hand out a number that exists.
	if len(matches) != 1:
		return
	rule, number = matches[0]
	if not cint(rule.get("compteur_continu")):
		return
	counter = frappe.db.get_value("Document Naming Rule", rule.name, "counter", for_update=True) or 0
	if counter and number == "%0*d" % (rule.prefix_digits, counter):
		frappe.db.set_value("Document Naming Rule", rule.name, "counter", counter - 1)


def make_existing_rules_continuous() -> None:
	"""Tick « Compteur continu » on every rule, and raise a counter left behind by the numbers Frappe
	16.68 gave without it, so that no number is given twice. Never lowers a counter."""
	for name in frappe.get_all("Document Naming Rule", pluck="name"):
		rule = frappe.get_doc("Document Naming Rule", name)
		values = {"compteur_continu": 1}
		last = last_number_given(rule)
		if last > cint(rule.counter):
			values["counter"] = last
		frappe.db.set_value("Document Naming Rule", name, values)


def last_number_given(rule) -> int:
	"""Highest number among the documents this rule could have named."""
	if not frappe.db.table_exists(rule.document_type):
		return 0
	pattern = re.compile(name_pattern(rule.prefix, frappe.new_doc(rule.document_type)) + r"(\d+)")
	names = frappe.get_all(rule.document_type, pluck="name")
	return max((int(m.group(1)) for m in map(pattern.fullmatch, map(str, names)) if m), default=0)


def number_in_name(rule, doc) -> str | None:
	"""The counter part of the document's name if this rule's prefix could have made the name."""
	match = re.fullmatch(name_pattern(rule.prefix, doc) + r"(\d+)", doc.name)
	return match.group(1) if match else None


def name_pattern(prefix, doc) -> str:
	"""Regex for what the prefix gives: dates of any day, other placeholders of any value."""
	pattern = ""
	for part in prefix.split("."):
		if not part or part.startswith("#"):
			continue
		if part in DATE_PARTS:
			pattern += r"\d{%d}" % DATE_PARTS[part]
		elif parse_naming_series([part], doc=doc) == part:
			pattern += re.escape(part)
		else:
			# A field or variable: its value may have changed on the draft since it was named.
			pattern += ".+?"
	return pattern
