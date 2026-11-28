# Copyright (c) 2026, jagapatibabu and contributors
# For license information, please see license.txt

from calendar import monthrange
from datetime import date, datetime, timedelta
from html import escape
from itertools import groupby

import frappe
from frappe import _
from frappe.utils import (
	cint,
	cstr,
	date_diff,
	format_datetime,
	format_time,
	formatdate,
	get_date_str,
	getdate,
	strip_html_tags,
)
from frappe.utils.nestedset import get_descendants_of

Filters = frappe._dict

REPORT_MONTHLY = "Monthly Attendance Report"
REPORT_SUMMARY = "Summary Wise Report"
REPORT_DAILY = "Daily Attendance Report"

STATUS_MAP = {
	"Present": "P",
	"Absent": "A",
	"Half Day/Other Half Absent": "HD/A",
	"Half Day/Other Half Present": "HD/P",
	"Work From Home": "WFH",
	"On Leave": "L",
	"Holiday": "H",
	"Weekly Off": "WO",
}

DAY_ABBR = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def execute(filters: Filters | None = None) -> tuple:
	filters = frappe._dict(filters or {})
	report_type = filters.get("report_type") or REPORT_MONTHLY

	if not filters.get("filter_based_on"):
		filters.filter_based_on = "Month"

	from_date, to_date = resolve_date_range(filters, report_type)
	filters.from_date = get_date_str(from_date)
	filters.to_date = get_date_str(to_date)

	companies = get_companies(filters)

	if report_type == REPORT_DAILY:
		return run_daily_report(filters, companies)
	if report_type == REPORT_SUMMARY:
		return run_summary_report(filters, companies, from_date, to_date)
	return run_monthly_report(filters, companies, from_date, to_date)


def resolve_date_range(filters: Filters, report_type: str) -> tuple[date, date]:
	if filters.filter_based_on == "Month":
		if not (filters.month and filters.year):
			frappe.throw(_("Please select Month and Year."))
		month = cint(filters.month)
		year = cint(filters.year)
		total_days = monthrange(year, month)[1]
		return date(year, month, 1), date(year, month, total_days)

	if not (filters.from_date and filters.to_date):
		frappe.throw(_("Please select From Date and To Date."))

	from_date = getdate(filters.from_date)
	to_date = getdate(filters.to_date)

	if from_date > to_date:
		frappe.throw(_("From Date cannot be greater than To Date."))

	if report_type == REPORT_MONTHLY and date_diff(to_date, from_date) > 90:
		frappe.throw(_("Please set a date range of 90 days or less for Monthly Attendance Report."))

	return from_date, to_date


def get_companies(filters: Filters) -> list[str]:
	if not filters.company:
		return []
	companies = [filters.company]
	companies.extend(get_descendants_of("Company", filters.company))
	return list(dict.fromkeys(companies))


def get_dates_list(from_date: date, to_date: date) -> list[date]:
	days = []
	cur = from_date
	while cur <= to_date:
		days.append(cur)
		cur += timedelta(days=1)
	return days


def get_active_employees(filters: Filters, companies: list[str]) -> list[dict]:
	emp_filters = {"status": "Active"}
	if frappe.db.has_column("Employee", "custom_is_director"):
		emp_filters["custom_is_director"] = ["!=", 1]
	if companies:
		emp_filters["company"] = ["in", companies]
	if filters.employee:
		emp_filters["name"] = filters.employee

	return frappe.get_all(
		"Employee",
		filters=emp_filters,
		fields=[
			"name",
			"employee_name",
			"company",
			"holiday_list",
			"default_shift",
			"date_of_joining",
		],
		order_by="name asc",
	)


def get_company_holiday_lists(companies: list[str]) -> dict[str, str]:
	comp_filters = {"name": ["in", companies]} if companies else {}
	rows = frappe.get_all("Company", filters=comp_filters, fields=["name", "default_holiday_list"])
	return {r.name: r.default_holiday_list for r in rows if r.default_holiday_list}


def get_holiday_map(
	employees: list[dict], company_hl_map: dict[str, str], from_date: date, to_date: date
) -> dict[str, dict[date, dict]]:
	holiday_lists = set()
	for emp in employees:
		hl = emp.holiday_list or company_hl_map.get(emp.company)
		if hl:
			holiday_lists.add(hl)

	if not holiday_lists:
		return {}

	holidays = frappe.get_all(
		"Holiday",
		filters={
			"parent": ["in", list(holiday_lists)],
			"holiday_date": ["between", [from_date, to_date]],
		},
		fields=["parent", "holiday_date", "weekly_off", "description"],
	)

	holiday_map = {}
	for h in holidays:
		holiday_map.setdefault(h.parent, {})[getdate(h.holiday_date)] = {
			"weekly_off": cint(h.weekly_off),
			"description": clean_html_text(h.description),
		}
	return holiday_map


def get_approved_leaves_map(
	employee_ids: list[str], from_date: date, to_date: date
) -> dict[str, dict[date, dict]]:
	if not employee_ids:
		return {}

	leaves = frappe.get_all(
		"Leave Application",
		filters={
			"employee": ["in", employee_ids],
			"docstatus": 1,
			"status": "Approved",
			"from_date": ["<=", to_date],
			"to_date": [">=", from_date],
		},
		fields=[
			"name",
			"employee",
			"leave_type",
			"posting_date",
			"from_date",
			"to_date",
			"half_day",
			"half_day_date",
			"total_leave_days",
			"description",
		],
		order_by="posting_date desc, creation desc",
	)

	leave_map = {}
	for la in leaves:
		start = max(getdate(la.from_date), from_date)
		end = min(getdate(la.to_date), to_date)
		cur = start
		while cur <= end:
			leave_map.setdefault(la.employee, {}).setdefault(cur, la)
			cur += timedelta(days=1)
	return leave_map


def get_attendance_records(
	employee_ids: list[str], companies: list[str], from_date: date, to_date: date
) -> list[dict]:
	if not employee_ids:
		return []

	att_filters = {
		"docstatus": 1,
		"employee": ["in", employee_ids],
		"attendance_date": ["between", [from_date, to_date]],
	}
	if companies:
		att_filters["company"] = ["in", companies]

	return frappe.get_all(
		"Attendance",
		filters=att_filters,
		fields=[
			"name",
			"employee",
			"attendance_date",
			"status",
			"half_day_status",
			"shift",
			"leave_type",
			"leave_application",
			"late_entry",
			"early_exit",
		],
		order_by="employee asc, attendance_date asc",
	)


def get_checkin_daily_summary(employee_ids: list[str], from_date: date, to_date: date) -> dict:
	if not employee_ids:
		return {}

	rows = frappe.db.sql(
		"""
		SELECT
			employee,
			DATE(time) AS att_date,
			MIN(time) AS first_in,
			MAX(time) AS last_out,
			COUNT(time) AS log_count,
			TIMESTAMPDIFF(MINUTE, MIN(time), MAX(time)) AS worked_minutes
		FROM `tabEmployee Checkin`
		WHERE employee IN %(employees)s
		  AND DATE(time) BETWEEN %(from_date)s AND %(to_date)s
		GROUP BY employee, DATE(time)
		""",
		{"employees": employee_ids, "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)
	summary = {}
	for r in rows:
		summary.setdefault(r.employee, {})[getdate(r.att_date)] = r
	return summary


# ---------------------------------------------------------------------
# 1. MONTHLY ATTENDANCE REPORT (DEFAULT)
# ---------------------------------------------------------------------
def run_monthly_report(filters: Filters, companies: list[str], from_date: date, to_date: date) -> tuple:
	employees = get_active_employees(filters, companies)
	if not employees:
		frappe.msgprint(_("No active employees found."), alert=True, indicator="orange")
		return [], [], None, None

	employee_ids = [e.name for e in employees]
	company_hl_map = get_company_holiday_lists(companies)
	holiday_map = get_holiday_map(employees, company_hl_map, from_date, to_date)
	leave_map = get_approved_leaves_map(employee_ids, from_date, to_date)
	attendance_records = get_attendance_records(employee_ids, companies, from_date, to_date)
	checkin_summary = get_checkin_daily_summary(employee_ids, from_date, to_date)

	attendance_map, _leave_dates = build_monthly_attendance_map(attendance_records)

	dates_list = get_dates_list(from_date, to_date)
	columns = get_monthly_columns(dates_list)

	data = []
	for emp in employees:
		hl_name = emp.holiday_list or company_hl_map.get(emp.company)
		emp_holidays = holiday_map.get(hl_name, {})
		emp_leaves = leave_map.get(emp.name, {})
		emp_att = attendance_map.get(emp.name)

		if not emp_att:
			if not (emp_leaves or emp.name in checkin_summary or filters.employee):
				continue
			emp_att = {emp.default_shift or "": {}}

		for status_dict in emp_att.values():
			row = {
				"employee": emp.name,
				"employee_name": emp.employee_name,
			}
			for d in dates_list:
				status = status_dict.get(d)
				if status is None:
					if d in emp_leaves:
						la = emp_leaves[d]
						if la.half_day and la.half_day_date and getdate(la.half_day_date) == d:
							status = "Half Day/Other Half Absent"
						else:
							status = "On Leave"
					elif d in emp_holidays:
						status = "Weekly Off" if emp_holidays[d]["weekly_off"] else "Holiday"

				row[d.strftime("%d-%m-%Y")] = STATUS_MAP.get(status, "")
			data.append(row)

	if not data:
		frappe.msgprint(_("No attendance records found for this criteria."), alert=True, indicator="orange")
		return columns, [], get_monthly_legend(), None

	return columns, data, get_monthly_legend(), None


def build_monthly_attendance_map(attendance_records: list[dict]) -> tuple[dict, dict]:
	attendance_map = {}
	leave_map = {}

	for d in attendance_records:
		att_date = getdate(d.attendance_date)
		shift = d.shift or ""
		status = d.status
		if status == "Half Day":
			if d.half_day_status == "Present":
				status = "Half Day/Other Half Present"
			else:
				status = "Half Day/Other Half Absent"

		if status == "On Leave":
			leave_map.setdefault(d.employee, {}).setdefault(shift, []).append(att_date)
			continue

		attendance_map.setdefault(d.employee, {}).setdefault(shift, {})[att_date] = status

	for employee, shift_leaves in leave_map.items():
		for assigned_shift, dates in shift_leaves.items():
			if employee not in attendance_map:
				attendance_map.setdefault(employee, {}).setdefault(assigned_shift, {})
			for dt in dates:
				for shift in attendance_map[employee]:
					attendance_map[employee][shift][dt] = "On Leave"

	return attendance_map, leave_map


def get_monthly_columns(dates_list: list[date]) -> list[dict]:
	columns = [
		{"label": _("Emp ID"), "fieldname": "employee", "fieldtype": "Data", "width": 125},
		{"label": _("Employee Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 150},
	]
	for d in dates_list:
		columns.append(
			{
				"label": f"{d.day} {DAY_ABBR[d.weekday()]}",
				"fieldname": d.strftime("%d-%m-%Y"),
				"fieldtype": "Data",
				"width": 65,
			}
		)
	return columns


def get_monthly_legend() -> str:
	colors = [
		"green",
		"red",
		"orange",
		"#914EE3",
		"green",
		"#318AD8",
		"#878787",
		"#878787",
	]
	html = ""
	for idx, (status, abbr) in enumerate(STATUS_MAP.items()):
		html += (
			f"<span style='border-left: 2px solid {colors[idx]}; "
			f"padding-right: 12px; padding-left: 5px; margin-right: 3px;'>"
			f"{_(status)} - {abbr}</span>"
		)
	html += "<span style='color:#6c757d; font-size:12px; margin-left:8px;'>(Click any status cell to view Check-In/Out, Working Hours, Holiday & Leave details)</span>"
	return html


# ---------------------------------------------------------------------
# 2. SUMMARY WISE REPORT
# ---------------------------------------------------------------------
def run_summary_report(filters: Filters, companies: list[str], from_date: date, to_date: date) -> tuple:
	employees = get_active_employees(filters, companies)
	leave_types = frappe.get_all("Leave Type", pluck="name", order_by="name asc")
	leave_fields = {
		leave_type: f"leave_type_{index}"
		for index, leave_type in enumerate(leave_types, start=1)
	}
	columns = get_summary_columns(leave_fields)

	if not employees:
		frappe.msgprint(_("No active employees found."), alert=True, indicator="orange")
		return columns, [], None, None

	employee_ids = [e.name for e in employees]
	company_hl_map = get_company_holiday_lists(companies)
	holiday_map = get_holiday_map(employees, company_hl_map, from_date, to_date)
	leave_map = get_approved_leaves_map(employee_ids, from_date, to_date)
	attendance_records = get_attendance_records(employee_ids, companies, from_date, to_date)
	checkin_summary = get_checkin_daily_summary(employee_ids, from_date, to_date)

	att_by_emp = {}
	for a in attendance_records:
		att_by_emp.setdefault(a.employee, []).append(a)

	dates_list = get_dates_list(from_date, to_date)
	data = []

	for emp in employees:
		emp_att = att_by_emp.get(emp.name, [])
		emp_leaves = leave_map.get(emp.name, {})
		emp_checkins = checkin_summary.get(emp.name, {})
		hl_name = emp.holiday_list or company_hl_map.get(emp.company)
		emp_holidays = holiday_map.get(hl_name, {})

		if not (emp_att or emp_leaves or emp_checkins or filters.employee):
			continue

		row = {
			"employee": emp.name,
			"employee_name": emp.employee_name,
			"total_present": 0.0,
			"total_leaves": 0.0,
			"total_absent": 0.0,
			"total_holidays": 0.0,
			"unmarked_days": 0.0,
			"total_late_entries": 0.0,
			"total_early_exits": 0.0,
		}
		for fieldname in leave_fields.values():
			row[fieldname] = 0.0

		att_dates_seen = set()
		late_dates = set()
		early_dates = set()

		for a in emp_att:
			dt = getdate(a.attendance_date)
			att_dates_seen.add(dt)

			if a.status in ("Present", "Work From Home"):
				row["total_present"] += 1.0
			elif a.status == "Absent":
				row["total_absent"] += 1.0
			elif a.status == "On Leave":
				if fieldname := leave_fields.get(a.leave_type):
					row["total_leaves"] += 1.0
					row[fieldname] += 1.0
			elif a.status == "Half Day":
				if a.leave_type:
					row["total_present"] += 0.5
					if fieldname := leave_fields.get(a.leave_type):
						row["total_leaves"] += 0.5
						row[fieldname] += 0.5
				elif a.half_day_status == "Present":
					row["total_present"] += 1.0
				else:
					row["total_present"] += 0.5
					row["total_absent"] += 0.5

			if cint(a.late_entry):
				late_dates.add(dt)
			if cint(a.early_exit):
				early_dates.add(dt)

		joined_date = getdate(emp.date_of_joining) if emp.date_of_joining else None
		for d in dates_list:
			ck = emp_checkins.get(d)
			if ck:
				if ck.first_in and ck.first_in.time() > datetime.strptime("09:30:00", "%H:%M:%S").time():
					late_dates.add(d)
				if cint(ck.log_count) > 1 and cint(ck.worked_minutes) < 540:
					early_dates.add(d)

			if d in att_dates_seen:
				continue
			if joined_date and d < joined_date:
				continue

			if d in emp_leaves:
				la = emp_leaves[d]
				inc = 0.5 if (la.half_day and la.half_day_date and getdate(la.half_day_date) == d) else 1.0
				if fieldname := leave_fields.get(la.leave_type):
					row["total_leaves"] += inc
					row[fieldname] += inc
			elif d in emp_holidays:
				row["total_holidays"] += 1.0
			else:
				row["unmarked_days"] += 1.0

		row["total_late_entries"] = float(len(late_dates))
		row["total_early_exits"] = float(len(early_dates))
		data.append(row)

	if not data:
		frappe.msgprint(_("No attendance records found for this criteria."), alert=True, indicator="orange")

	return columns, data, None, None


def get_summary_columns(leave_fields: dict[str, str]) -> list[dict]:
	columns = [
		{"label": _("Emp ID"), "fieldname": "employee", "fieldtype": "Data", "width": 125},
		{"label": _("Employee Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 150},
		{"label": _("Total Present"), "fieldname": "total_present", "fieldtype": "Float", "width": 115},
		{"label": _("Total Leaves"), "fieldname": "total_leaves", "fieldtype": "Float", "width": 115},
		{"label": _("Total Absent"), "fieldname": "total_absent", "fieldtype": "Float", "width": 115},
		{"label": _("Total Holidays"), "fieldname": "total_holidays", "fieldtype": "Float", "width": 120},
		{"label": _("Unmarked Days"), "fieldname": "unmarked_days", "fieldtype": "Float", "width": 125},
	]
	for leave_type, fieldname in leave_fields.items():
		columns.append(
			{
				"label": _(leave_type),
				"fieldname": fieldname,
				"fieldtype": "Float",
				"width": 125,
			}
		)
	columns.extend(
		[
			{
				"label": _("Total Late Entries"),
				"fieldname": "total_late_entries",
				"fieldtype": "Float",
				"width": 135,
			},
			{
				"label": _("Total Early Exits"),
				"fieldname": "total_early_exits",
				"fieldtype": "Float",
				"width": 135,
			},
		]
	)
	return columns


# ---------------------------------------------------------------------
# 3. DAILY ATTENDANCE REPORT
# ---------------------------------------------------------------------
def run_daily_report(filters: Filters, companies: list[str]) -> tuple:
	columns = [
		{"label": _("Date"), "fieldname": "attendance_date", "fieldtype": "Date", "width": 165},
		{"label": _("Emp ID"), "fieldname": "employee", "fieldtype": "Data", "width": 125},
		{"label": _("Employee Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 210},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 155},
		{"label": _("Check In"), "fieldname": "check_in", "fieldtype": "Time", "width": 100},
		{"label": _("Check Out"), "fieldname": "check_out", "fieldtype": "Time", "width": 100},
		{"label": _("Worked Hours"), "fieldname": "worked_hours", "fieldtype": "Data", "width": 120},
		{"label": _("Late Entry By"), "fieldname": "late_entry_by", "fieldtype": "Data", "width": 110},
		{"label": _("Early Exit By"), "fieldname": "early_exit_by", "fieldtype": "Data", "width": 110},
	]

	conditions = ["e.status = 'Active'"]
	if frappe.db.has_column("Employee", "custom_is_director"):
		conditions.append("COALESCE(e.custom_is_director, 0) != 1")
	params = {
		"from_date": filters.from_date,
		"to_date": filters.to_date,
	}

	if filters.employee:
		conditions.append("e.name = %(employee)s")
		params["employee"] = filters.employee

	if companies:
		conditions.append("e.company IN %(companies)s")
		params["companies"] = companies

	where_clause = " AND ".join(conditions)

	query = f"""
		WITH RECURSIVE date_range AS (
			SELECT %(from_date)s AS attendance_date
			UNION ALL
			SELECT DATE_ADD(attendance_date, INTERVAL 1 DAY)
			FROM date_range
			WHERE attendance_date < %(to_date)s
		)
		SELECT
			dr.attendance_date AS attendance_date,
			e.name AS employee,
			e.employee_name AS employee_name,
			MAX(h.holiday_date) IS NOT NULL AS is_holiday,

			TIME(MIN(ec.time)) AS check_in,

			CASE
				WHEN COUNT(ec.time) > 1
				THEN TIME(MAX(ec.time))
				ELSE NULL
			END AS check_out,

			CASE
				WHEN COUNT(ec.time) > 1
					 AND TIMESTAMPDIFF(MINUTE, MIN(ec.time), MAX(ec.time)) > 0
				THEN CONCAT(
						FLOOR(TIMESTAMPDIFF(MINUTE, MIN(ec.time), MAX(ec.time)) / 60),
						'hrs ',
						MOD(TIMESTAMPDIFF(MINUTE, MIN(ec.time), MAX(ec.time)), 60),
						'min'
					 )
				ELSE NULL
			END AS worked_hours,

			CASE
				WHEN COUNT(ec.time) > 0
					 AND TIME(MIN(ec.time)) > '09:30:00'
				THEN CONCAT(
						FLOOR(
							TIMESTAMPDIFF(
								MINUTE,
								CONCAT(dr.attendance_date, ' 09:30:00'),
								MIN(ec.time)
							) / 60
						),
						'hrs ',
						MOD(
							TIMESTAMPDIFF(
								MINUTE,
								CONCAT(dr.attendance_date, ' 09:30:00'),
								MIN(ec.time)
							),
							60
						),
						'min'
					 )
				ELSE NULL
			END AS late_entry_by,

			CASE
				WHEN COUNT(ec.time) > 1
					 AND TIMESTAMPDIFF(MINUTE, MIN(ec.time), MAX(ec.time)) < 540
				THEN CONCAT(
						FLOOR(
							(540 - TIMESTAMPDIFF(MINUTE, MIN(ec.time), MAX(ec.time))) / 60
						),
						'hrs ',
						MOD(
							(540 - TIMESTAMPDIFF(MINUTE, MIN(ec.time), MAX(ec.time))),
							60
						),
						'min'
					 )
				ELSE NULL
			END AS early_exit_by,

			CASE
				WHEN MAX(h.holiday_date) IS NOT NULL
					THEN IF(COUNT(ec.time) > 0, 'Worked on Holiday', 'Holiday')
				WHEN MAX(la.name) IS NOT NULL
					THEN MAX(la.leave_type)
				WHEN COUNT(ec.time) > 1
					 AND TIMESTAMPDIFF(MINUTE, MIN(ec.time), MAX(ec.time)) >= 480
					THEN 'Present'
				WHEN COUNT(ec.time) = 1
					 AND dr.attendance_date = CURDATE()
					THEN 'IN Office'
				WHEN COUNT(ec.time) = 1
					 AND dr.attendance_date < CURDATE()
					THEN 'Half Day'
				WHEN COUNT(ec.time) > 1
					 AND TIMESTAMPDIFF(MINUTE, MIN(ec.time), MAX(ec.time)) < 480
					THEN 'Half Day'
				ELSE 'Absent'
			END AS status

		FROM date_range dr
		CROSS JOIN `tabEmployee` e
		LEFT JOIN `tabCompany` c
			ON c.name = e.company
		LEFT JOIN `tabEmployee Checkin` ec
			ON ec.employee = e.name
		   AND DATE(ec.time) = dr.attendance_date
		LEFT JOIN `tabHoliday` h
			ON h.holiday_date = dr.attendance_date
		   AND h.parent = COALESCE(NULLIF(e.holiday_list, ''), c.default_holiday_list)
		LEFT JOIN `tabLeave Application` la
			ON la.employee = e.name
		   AND dr.attendance_date BETWEEN la.from_date AND la.to_date
		   AND la.docstatus = 1
		   AND la.status = 'Approved'
		WHERE {where_clause}
		GROUP BY dr.attendance_date, e.name, e.employee_name
		ORDER BY dr.attendance_date ASC, e.employee_name ASC, e.name ASC
	"""

	rows = frappe.db.sql(query, params, as_dict=True)
	data = []
	holiday_dates = []
	for attendance_date, date_rows in groupby(rows, key=lambda row: row.attendance_date):
		employees = []
		for row in date_rows:
			if row.is_holiday:
				if not holiday_dates or holiday_dates[-1] != attendance_date:
					holiday_dates.append(attendance_date)
				if row.check_in is None:
					continue
			row.attendance_date = None
			row.indent = 1
			employees.append(row)
		if employees:
			data.append({"attendance_date": attendance_date, "indent": 0})
			data.extend(employees)

	notice = None
	if holiday_dates:
		months = []
		for month, dates in groupby(holiday_dates, key=lambda day: getdate(day).replace(day=1)):
			days = ", ".join(str(getdate(day).day) for day in dates)
			months.append(f"{formatdate(month, 'MMM yyyy')} ({days})")
		notice = f"<strong>{escape(_('Holiday dates'))}</strong> &middot; {escape('; '.join(months))}"
	return columns, data, notice, None


# ---------------------------------------------------------------------
# WHITELISTED HELPERS (YEARS & CELL DETAILS DIALOG)
# ---------------------------------------------------------------------
@frappe.whitelist()
def get_attendance_years() -> str:
	rows = frappe.db.sql(
		"""
		SELECT YEAR(attendance_date) FROM tabAttendance WHERE attendance_date IS NOT NULL
		UNION
		SELECT YEAR(time) FROM `tabEmployee Checkin` WHERE time IS NOT NULL
		"""
	)
	year = getdate().year
	years = set(range(year - 10, year + 2))
	years.update(cint(recorded_year) for (recorded_year,) in rows if recorded_year)
	return "\n".join(str(value) for value in sorted(years, reverse=True))


@frappe.whitelist()
def get_cell_details(employee: str, attendance_date: str, status_abbr: str | None = None) -> dict:
	if not employee or not attendance_date:
		frappe.throw(_("Employee and Attendance Date are required."))

	frappe.has_permission("Employee", "read", employee, throw=True)
	att_date = getdate(attendance_date)

	emp = frappe.db.get_value(
		"Employee",
		employee,
		["name", "employee_name", "company", "holiday_list", "default_shift"],
		as_dict=True,
	)
	if not emp:
		frappe.throw(_("Employee {0} not found.").format(employee))

	# 1. Employee Checkin records (First = Check IN, Last = Check OUT)
	checkins = frappe.db.sql(
		"""
		SELECT name, time, log_type, device_id
		FROM `tabEmployee Checkin`
		WHERE employee = %(employee)s
		  AND DATE(time) = %(att_date)s
		ORDER BY time ASC
		""",
		{"employee": employee, "att_date": att_date},
		as_dict=True,
	)

	first_checkin = checkins[0] if checkins else None
	last_checkin = checkins[-1] if len(checkins) > 1 else None

	check_in_display = format_datetime(first_checkin.time, "hh:mm:ss a") if first_checkin else None
	check_out_display = format_datetime(last_checkin.time, "hh:mm:ss a") if last_checkin else None

	working_hours_display = None
	if first_checkin and last_checkin:
		total_seconds = int((last_checkin.time - first_checkin.time).total_seconds())
		if total_seconds >= 0:
			hrs = total_seconds // 3600
			mins = (total_seconds % 3600) // 60
			working_hours_display = f"{hrs} hrs {mins} min"

	# 2. Holiday lookup
	hl_name = emp.holiday_list or frappe.get_cached_value("Company", emp.company, "default_holiday_list")
	holiday_info = None
	if hl_name:
		holiday_row = frappe.db.get_value(
			"Holiday",
			{"parent": hl_name, "holiday_date": att_date},
			["holiday_date", "weekly_off", "description"],
			as_dict=True,
		)
		if holiday_row:
			desc = clean_html_text(holiday_row.description)
			holiday_info = {
				"holiday_list": hl_name,
				"weekly_off": cint(holiday_row.weekly_off),
				"description": desc or ("Weekly Off" if holiday_row.weekly_off else "Holiday"),
			}

	# 3. Attendance record
	attendance = frappe.db.get_value(
		"Attendance",
		{"employee": employee, "attendance_date": att_date, "docstatus": 1},
		[
			"name",
			"status",
			"half_day_status",
			"shift",
			"leave_type",
			"leave_application",
			"in_time",
			"out_time",
			"working_hours",
			"late_entry",
			"early_exit",
		],
		as_dict=True,
	)

	# 4. Leave Application lookup (from Attendance link or date range)
	leave_info = None
	la_name = attendance.leave_application if attendance else None
	if la_name:
		leave_info = frappe.db.get_value(
			"Leave Application",
			la_name,
			[
				"name",
				"leave_type",
				"posting_date",
				"from_date",
				"to_date",
				"total_leave_days",
				"half_day",
				"status",
				"description",
			],
			as_dict=True,
		)

	if not leave_info:
		leaves = frappe.get_all(
			"Leave Application",
			filters={
				"employee": employee,
				"docstatus": 1,
				"status": "Approved",
				"from_date": ["<=", att_date],
				"to_date": [">=", att_date],
			},
			fields=[
				"name",
				"leave_type",
				"posting_date",
				"from_date",
				"to_date",
				"total_leave_days",
				"half_day",
				"status",
				"description",
			],
			order_by="posting_date desc, creation desc",
			limit=1,
		)
		if leaves:
			leave_info = leaves[0]

	if not leave_info and attendance and attendance.leave_type:
		leave_info = {
			"name": None,
			"leave_type": attendance.leave_type,
			"posting_date": att_date,
			"from_date": att_date,
			"to_date": att_date,
			"total_leave_days": 0.5 if attendance.status == "Half Day" else 1.0,
			"half_day": 1 if attendance.status == "Half Day" else 0,
			"status": "Approved",
			"description": "",
		}

	if leave_info:
		leave_info["posting_date_formatted"] = (
			formatdate(leave_info["posting_date"]) if leave_info.get("posting_date") else None
		)
		leave_info["from_date_formatted"] = (
			formatdate(leave_info["from_date"]) if leave_info.get("from_date") else None
		)
		leave_info["to_date_formatted"] = (
			formatdate(leave_info["to_date"]) if leave_info.get("to_date") else None
		)

	return {
		"employee": emp.name,
		"employee_name": emp.employee_name,
		"attendance_date": get_date_str(att_date),
		"attendance_date_formatted": f"{formatdate(att_date)} ({DAY_ABBR[att_date.weekday()]})",
		"status_abbr": status_abbr or "",
		"attendance": attendance,
		"check_in": check_in_display,
		"check_out": check_out_display,
		"checkin_count": len(checkins),
		"first_checkin_name": first_checkin.name if first_checkin else None,
		"last_checkin_name": last_checkin.name if last_checkin else None,
		"working_hours": working_hours_display,
		"holiday": holiday_info,
		"leave": leave_info,
	}


def clean_html_text(raw_html: str | None) -> str:
	if not raw_html:
		return ""
	return strip_html_tags(cstr(raw_html)).strip()
