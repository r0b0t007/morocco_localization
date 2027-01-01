app_name = "morocco_localization"
app_title = "Morocco Localization"
app_publisher = "Fake Company SARL"
app_description = "Moroccan localization for ERPNext: CGNC chart, TVA, ICE/IF/RC, art. 145 print formats, SIMPL-TVA, payment delays, cash rules, cheques and LCN"
app_email = "ahmedchioua@gmail.com"
app_license = "gpl-3.0"

# Apps
# ------------------

required_apps = ["erpnext"]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "morocco_localization",
# 		"logo": "/assets/morocco_localization/logo.png",
# 		"title": "Morocco Localization",
# 		"route": "/morocco_localization",
# 		"has_permission": "morocco_localization.api.permission.has_app_permission",
# 	}
# ]

# The dock, the rail down the left of the desk, is a document rather than a hook. Author it in
# Manage Dock on a developer-mode site and press Export to App, and it is written to
# `morocco_localization/dock/morocco_localization/morocco_localization.json` for git to carry. An app that ships none has no
# rail: its sidebar gets a switcher in the header instead.
#
# A companion app, one that extends a host app rather than standing on its own, says so with
# `mount_on` on that same record, and its entries are appended to the host's rail. Mounting keeps
# the companion off the apps screen, so it takes precedence over any add_to_apps_screen above.

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/morocco_localization/css/morocco_localization.css"
# app_include_js = "/assets/morocco_localization/js/morocco_localization.js"

# include js, css files in header of web template
# web_include_css = "/assets/morocco_localization/css/morocco_localization.css"
# web_include_js = "/assets/morocco_localization/js/morocco_localization.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "morocco_localization/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_kanban_js = {"doctype" : "public/js/doctype_kanban.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "morocco_localization/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# ml_facture(doc): the content of the "Facture Maroc" print format (CHW-104).
jinja = {
	"methods": ["morocco_localization.invoice_print.ml_facture"],
}

# Legal identifiers on Company, Customer, Supplier and Sales Invoice (CHW-103). « Compteur continu »
# on naming rules, with their counter editable again (CHW-109).
fixtures = [
	{"dt": "Custom Field", "filters": [["module", "=", "Morocco Localization"]]},
	{"dt": "Property Setter", "filters": [["module", "=", "Morocco Localization"]]},
]

# Installation
# ------------

# before_install = "morocco_localization.install.before_install"
# Morocco's regions as territories (CHW-109). On a new site the setup wizard runs after the apps
# are installed and creates the territory tree: the regions are set up once it is done.
# A site with companies already: their « Morroco VAT » tax templates are renamed (CHW-102).
after_install = [
	"morocco_localization.regions.after_install",
	"morocco_localization.tax_templates.after_install",
]
setup_wizard_complete = "morocco_localization.regions.after_setup_wizard"

# Cheque account for companies created before the setting or by a fixture (CHW-110). Default print
# of sales invoices, set again after ERPNext's own (CHW-104).
after_migrate = [
	"morocco_localization.cheque_account.setup_all_companies",
	"morocco_localization.default_print.apply_default_print_format",
]

# Uninstallation
# ------------

# before_uninstall = "morocco_localization.uninstall.before_uninstall"
# after_uninstall = "morocco_localization.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "morocco_localization.utils.before_app_install"
# after_app_install = "morocco_localization.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "morocco_localization.utils.before_app_uninstall"
# after_app_uninstall = "morocco_localization.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "morocco_localization.build.after_build"

# To hook into the build process of other apps
# The list of apps being built is passed as an argument

# after_app_build = "morocco_localization.build.after_app_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "morocco_localization.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["morocco_localization.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	# Deleting the draft with a naming rule's last number gives it back, as Frappe does for a
	# naming series: continuous invoice numbers (CHW-109).
	"*": {
		"on_trash": "morocco_localization.numbering.give_back_last_rule_number",
	},
	# Legal invoice number given at validation, when turned on in Morocco Localization Settings
	# (CHW-109).
	"Sales Invoice": {
		# The customer's ICE, IF and RC kept on the invoice (CHW-103).
		# What the invoice could not print truthfully is refused (CHW-104).
		"validate": [
			"morocco_localization.legal_identifiers.copy_customer_identifiers",
			"morocco_localization.invoice_print.validate_invoice",
		],
		"before_submit": "morocco_localization.invoice_numbering.before_submit",
		"on_submit": [
			"morocco_localization.invoice_numbering.on_submit",
			"morocco_localization.legal_identifiers.warn_missing",
		],
		"before_cancel": "morocco_localization.invoice_numbering.before_cancel",
		"before_print": "morocco_localization.invoice_numbering.before_print",
	},
	"Auto Repeat": {
		"validate": "morocco_localization.invoice_numbering.validate_auto_repeat",
	},
	"Print Settings": {
		"validate": "morocco_localization.invoice_numbering.keep_draft_heading",
	},
	# A new company gets its account for cheques to cash, when turned on (CHW-110), and ERPNext's
	# « Morroco VAT » tax templates renamed « Morocco VAT » (CHW-102).
	"Company": {
		"validate": "morocco_localization.legal_identifiers.validate_ice",
		"on_update": [
			"morocco_localization.cheque_account.company_saved",
			"morocco_localization.tax_templates.company_saved",
		],
	},
	"Customer": {
		"validate": "morocco_localization.legal_identifiers.validate_ice",
	},
	"Supplier": {
		"validate": "morocco_localization.legal_identifiers.validate_ice",
	},
	# Frappe HRMS, when installed (CHW-379). This app does not require HRMS.
	"Expense Claim": {
		"validate": "morocco_localization.expense_claim.validate",
	},
}

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"morocco_localization.tasks.all"
# 	],
# 	"daily": [
# 		"morocco_localization.tasks.daily"
# 	],
# 	"hourly": [
# 		"morocco_localization.tasks.hourly"
# 	],
# 	"weekly": [
# 		"morocco_localization.tasks.weekly"
# 	],
# 	"monthly": [
# 		"morocco_localization.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "morocco_localization.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# The amount in words in French on the sales documents, printed for Moroccan customers (CHW-104).
# Purchase documents keep the user's language: orders go to foreign suppliers.
extend_doctype_class = {
	doctype: ["morocco_localization.amount_in_words.FrenchAmountInWords"]
	for doctype in ("Quotation", "Sales Order", "Delivery Note", "Sales Invoice")
}
# The « create default tax template » button makes ERPNext's « Morroco VAT » templates (CHW-102).
extend_doctype_class["Company"] = ["morocco_localization.tax_templates.CompanyTaxTemplates"]
# Naming rules that keep one counter from a month to the next (CHW-109).
extend_doctype_class["Document Naming Rule"] = ["morocco_localization.numbering.ContinuousCounter"]

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "morocco_localization.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "morocco_localization.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["morocco_localization.utils.before_request"]
# after_request = ["morocco_localization.utils.after_request"]

# Job Events
# ----------
# before_job = ["morocco_localization.utils.before_job"]
# after_job = ["morocco_localization.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"morocco_localization.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []
