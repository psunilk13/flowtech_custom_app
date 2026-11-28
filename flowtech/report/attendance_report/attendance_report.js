// Copyright (c) 2026, jagapatibabu and contributors
// For license information, please see license.txt

frappe.query_reports["Attendance Report"] = {
	filters: [
		{
			fieldname: "report_type",
			label: __("Report Type"),
			fieldtype: "Select",
			options: [
				"Monthly Attendance Report",
				"Summary Wise Report",
				"Daily Attendance Report",
			],
			default: "Monthly Attendance Report",
			reqd: 1,
			on_change: (report) => {
					report.refresh();
			},
		},
		{
			fieldname: "filter_based_on",
			label: __("Filter Based On"),
			fieldtype: "Select",
			options: ["Month", "Date Range"],
			default: "Month",
			reqd: 1,
			on_change: (report) => {
				const filter_based_on = frappe.query_report.get_filter_value("filter_based_on");
				if (filter_based_on === "Month") {
					set_reqd_filter("month", true);
					set_reqd_filter("year", true);
					set_reqd_filter("from_date", false);
					set_reqd_filter("to_date", false);
				} else {
					set_reqd_filter("month", false);
					set_reqd_filter("year", false);
					set_reqd_filter("from_date", true);
					set_reqd_filter("to_date", true);
					sync_default_dates_from_month();
				}
				report.refresh();
			},
		},
		{
			fieldname: "month",
			label: __("Month"),
			fieldtype: "Select",
			options: [
				{ value: 1, label: __("Jan") },
				{ value: 2, label: __("Feb") },
				{ value: 3, label: __("Mar") },
				{ value: 4, label: __("Apr") },
				{ value: 5, label: __("May") },
				{ value: 6, label: __("June") },
				{ value: 7, label: __("July") },
				{ value: 8, label: __("Aug") },
				{ value: 9, label: __("Sep") },
				{ value: 10, label: __("Oct") },
				{ value: 11, label: __("Nov") },
				{ value: 12, label: __("Dec") },
			],
			default: frappe.datetime.str_to_obj(frappe.datetime.get_today()).getMonth() + 1,
			reqd: 1,
			depends_on: "eval:doc.filter_based_on == 'Month'",
		},
		{
			fieldname: "year",
			label: __("Year"),
			fieldtype: "Select",
			options: get_default_attendance_years(),
			default: String(frappe.datetime.str_to_obj(frappe.datetime.get_today()).getFullYear()),
			reqd: 1,
			depends_on: "eval:doc.filter_based_on == 'Month'",
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			depends_on: "eval:doc.filter_based_on == 'Date Range'",
			on_change: validate_date_range,
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			depends_on: "eval:doc.filter_based_on == 'Date Range'",
			on_change: validate_date_range,
		},
		{
			fieldname: "employee",
			label: __("Employee"),
			fieldtype: "Link",
			options: "Employee",
			get_query: () => {
				const company = frappe.query_report.get_filter_value("company");
				if (company) {
					return { filters: { company: company } };
				}
				return {};
			},
		},
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
	],

	onload: function (report) {
		setup_attendance_exports(report);

		// Delegated click handler for Monthly Attendance Report status cells
		$(report.page.main)
			.off("click.att_cell")
			.on("click.att_cell", ".att-cell-link", function (e) {
				e.preventDefault();
				e.stopPropagation();
				const $el = $(this);
				const employee = $el.attr("data-employee");
				const dateStr = $el.attr("data-date");
				const statusAbbr = $el.attr("data-status");
				if (employee && dateStr) {
					open_attendance_detail_dialog(employee, dateStr, statusAbbr);
				}
			});

		return frappe.call({
			method: "my_flowtech_app.flowtech.report.attendance_report.attendance_report.get_attendance_years",
			callback: function (r) {
				if (!r.message) return;
				const year_filter = report.get_filter("year");
				const selected_year = String(year_filter.get_value() || year_filter.df.default);
				year_filter.df.options = r.message;
				year_filter.refresh();
				year_filter.set_input(selected_year);
			},
		});
	},

	formatter: function (value, row, column, data, default_formatter) {
		const raw_value = value;
		value = default_formatter(value, row, column, data);
		const report_type = frappe.query_report.get_filter_value("report_type") || "Monthly Attendance Report";

		if (report_type === "Monthly Attendance Report") {
			if (column && column.fieldname && /^\d{2}-\d{2}-\d{4}$/.test(column.fieldname) && raw_value) {
				const color = get_monthly_status_color(raw_value);
				const isoDate = ddmmyyyy_to_iso(column.fieldname);
				const emp = frappe.utils.escape_html((data && data.employee) || "");
				const st = frappe.utils.escape_html(String(raw_value));
				return `<a href="javascript:void(0)" class="att-cell-link" data-employee="${emp}" data-date="${isoDate}" data-status="${st}" style="color:${color}; font-weight:600; text-decoration:none; cursor:pointer; display:inline-block; width:100%;" title="${__("Click to view Check-In/Out & Details")}">${st}</a>`;
			}
		} else if (report_type === "Daily Attendance Report") {
			if (data?.indent === 0) {
				return column?.fieldname === "attendance_date" ? "<strong>" + value + "</strong>" : "";
			}
			if (column?.fieldname === "employee_name" && raw_value) {
				return '<strong>' + value + '</strong>';
			}
			if (column?.fieldname === "status" && raw_value) {
				const status_colors = new Map([
					["Present", "green"],
					["Absent", "red"],
					["Half Day", "orange"],
					["IN Office", "blue"],
					["Worked on Holiday", "purple"],
				]);
				const color = status_colors.get(raw_value) || "blue";
				return '<span class="indicator-pill ' + color + '">' +
					frappe.utils.escape_html(String(raw_value)) + '</span>';
			}
			if (["late_entry_by", "early_exit_by"].includes(column?.fieldname) && raw_value) {
				return '<span class="indicator-pill orange">' +
					frappe.utils.escape_html(String(raw_value)) + '</span>';
			}
		}

		return value;
	},
};

function setup_attendance_exports(report) {
	report.page.clear_menu();
	report.page.hide_menu();
	report.page.clear_actions_menu();
	report.page.hide_actions_menu();

	// Frappe rebuilds the toolbar when results arrive. Its Query Report
	// instance is shared, so keep the standard controls on other reports.
	if (!report.attendance_toolbar_configured) {
		for (const method of ["add_chart_buttons_to_toolbar", "add_card_button_to_toolbar"]) {
			const original = report[method];
			report[method] = function (...args) {
				if (this.report_name !== "Attendance Report") {
					return original.apply(this, args);
				}
			};
		}
		report.attendance_toolbar_configured = true;
	}

	const doctype = report.report_doc.ref_doctype;
	if (frappe.model.can_export(doctype)) {
		report.page.add_inner_button(__("Export as Excel"), () => {
			if (!has_attendance_export_rows(report)) return;
			const filters = report.get_filter_values(true);
			const applied_filters = report.get_applied_filters(filters);
			if (report.prepared_report_name) filters.prepared_report_name = report.prepared_report_name;
			report.make_access_log("Export", "Excel");
			open_url_post(frappe.request.url, {
				cmd: "frappe.desk.query_report.export_query",
				report_name: report.report_name,
				file_format_type: "Excel",
				filters,
				applied_filters,
				custom_columns: report.custom_columns || [],
				include_filters: 1,
				visible_idx: [...report.datatable.bodyRenderer.visibleRowIndices],
			});
		});
	}
	if (frappe.model.can_print(doctype)) {
		report.page.add_inner_button(__("Export as PDF"), () => {
			if (!has_attendance_export_rows(report)) return;
			download_attendance_pdf(report);
		});
	}
}

function get_default_attendance_years() {
	const year = frappe.datetime.str_to_obj(frappe.datetime.get_today()).getFullYear();
	return Array.from({ length: 12 }, (_, index) => String(year + 1 - index)).join("\n");
}

function download_attendance_pdf(report) {
	const esc = (value) => frappe.utils.escape_html(String(value ?? ""));
	const filters = report.get_filter_values();
	const report_type = filters.report_type || "Monthly Attendance Report";
	const daily = report_type === "Daily Attendance Report";
	const columns = report.get_visible_columns();
	const rows = daily ? report.data : report.get_data_for_print();
	const subtitle = Object.entries(report.get_applied_filters(filters))
		.filter(([label]) => label !== __("Report Type"))
		.map(([label, value]) => esc(label) + " " + esc(value))
		.join(" &middot; ");
	const notice = daily && report.raw_data.message ? "<p>" + report.raw_data.message + "</p>" : "";

	const bands = [];
	if (report_type === "Monthly Attendance Report" && columns.length > 17) {
		const employee_fields = ["employee", "employee_name"];
		const employee_columns = columns.filter((column) => employee_fields.includes(column.fieldname));
		const day_columns = columns.filter((column) => !employee_fields.includes(column.fieldname));
		const days_per_page = 17 - employee_columns.length;
		for (let offset = 0; offset < day_columns.length; offset += days_per_page) {
			bands.push([...employee_columns, ...day_columns.slice(offset, offset + days_per_page)]);
		}
	} else {
		bands.push(columns);
	}
	const tables = bands.map((band) => {
		const headers = band.map((column) => "<th>" + esc(column.label) + "</th>").join("");
		const body = rows.map((row) => {
			if (daily && row.indent === 0) {
				const date = frappe.datetime.str_to_user(row.attendance_date);
				return '<tr class="date"><th colspan="' + band.length + '">' + esc(date) + "</th></tr>";
			}
			return "<tr>" + band.map((column) => {
				const raw = row[column.fieldname];
				const value = raw && column.fieldtype === "Date" ? frappe.datetime.str_to_user(raw) : raw;
				return "<td>" + esc(value) + "</td>";
			}).join("") + "</tr>";
		}).join("");
		return "<table><thead><tr>" + headers + "</tr></thead><tbody>" + body + "</tbody></table>";
	}).join("");

	const html = `<!doctype html>
		<html><head><meta charset="utf-8"><style>
			body { color: #1d2939; font: 11px sans-serif; }
			h1 { font-size: 21px; margin: 0 0 8px; }
			p { margin: 0 0 12px; }
			table { border-collapse: collapse; width: 100%; table-layout: fixed; }
			table + table { page-break-before: always; }
			thead { display: table-header-group; }
			tr { page-break-inside: avoid; }
			th, td { border: 1px solid #d0d5dd; padding: 5px; text-align: left; word-wrap: break-word; }
			thead th { background: #e8eef6; }
			.date th { background: #f0f4f8; }
		</style></head><body>
			<h1>${esc(__(report_type))}</h1><p>${subtitle}</p>${notice}${tables}
		</body></html>`;
	open_url_post("/api/method/frappe.utils.print_format.report_to_pdf", {
		html,
		orientation: "Landscape",
	});
}

function has_attendance_export_rows(report) {
	if (report.$report.is(":visible") && report.datatable?.bodyRenderer.visibleRowIndices?.length && report.data?.length) {
		return true;
	}
	frappe.msgprint(__("No attendance rows to export."));
	return false;
}

function get_monthly_status_color(abbr) {
	if (abbr === "HD/P") return "#914EE3";
	if (abbr === "HD/A") return "orange";
	if (abbr === "P" || abbr === "WFH") return "green";
	if (abbr === "A") return "red";
	if (abbr === "L") return "#318AD8";
	return "#878787";
}

function ddmmyyyy_to_iso(ddmmyyyy) {
	const parts = String(ddmmyyyy).split("-");
	if (parts.length !== 3) return ddmmyyyy;
	return `${parts[2]}-${parts[1]}-${parts[0]}`;
}

function set_reqd_filter(fieldname, is_reqd) {
	const filter = frappe.query_report.get_filter(fieldname);
	if (!filter) return;
	filter.df.reqd = is_reqd;
	filter.refresh();
}

function sync_default_dates_from_month() {
	const from_val = frappe.query_report.get_filter_value("from_date");
	const to_val = frappe.query_report.get_filter_value("to_date");
	if (from_val && to_val) return;

	const month = parseInt(frappe.query_report.get_filter_value("month"), 10) || (new Date().getMonth() + 1);
	const year = parseInt(frappe.query_report.get_filter_value("year"), 10) || new Date().getFullYear();
	const pad = (n) => (n < 10 ? "0" + n : "" + n);
	const lastDay = new Date(year, month, 0).getDate();

	if (!from_val) {
		frappe.query_report.set_filter_value("from_date", `${year}-${pad(month)}-01`, false);
	}
	if (!to_val) {
		frappe.query_report.set_filter_value("to_date", `${year}-${pad(month)}-${pad(lastDay)}`, false);
	}
}

function validate_date_range(report) {
	const from_date = frappe.query_report.get_filter_value("from_date");
	const to_date = frappe.query_report.get_filter_value("to_date");
	const report_type = frappe.query_report.get_filter_value("report_type") || "Monthly Attendance Report";
	if (!(from_date && to_date)) return;

	const start = frappe.datetime.str_to_obj(from_date);
	const end = frappe.datetime.str_to_obj(to_date);
	const day_diff = Math.floor((end - start) / (24 * 60 * 60 * 1000));
	if (day_diff < 0) {
		frappe.throw(__("From Date cannot be greater than To Date."));
	}
	if (report_type === "Monthly Attendance Report" && day_diff > 90) {
		frappe.throw({
			message: __("Please set a date range of 90 days or less for Monthly Attendance Report."),
			title: __("Date Range Exceeded"),
		});
	}
	report.refresh();
}

function open_attendance_detail_dialog(employee, attendance_date, status_abbr) {
	frappe.call({
		method: "my_flowtech_app.flowtech.report.attendance_report.attendance_report.get_cell_details",
		args: {
			employee: employee,
			attendance_date: attendance_date,
			status_abbr: status_abbr,
		},
		freeze: true,
		callback: function (r) {
			if (!r.message) return;
			const d = r.message;
			const statusColor = get_monthly_status_color(status_abbr);

			let statusLabel = status_abbr || "-";
			if (d.attendance && d.attendance.status) {
				statusLabel = `${d.attendance.status}${status_abbr ? " (" + status_abbr + ")" : ""}`;
			} else if (status_abbr === "L" && d.leave) {
				statusLabel = `On Leave (L)`;
			} else if (status_abbr === "WO") {
				statusLabel = `Weekly Off (WO)`;
			} else if (status_abbr === "H") {
				statusLabel = `Holiday (H)`;
			}

			const esc = frappe.utils.escape_html;
			const checkInVal = d.check_in ? esc(d.check_in) : `<span class="text-muted">${__("No Check-In Record")}</span>`;
			const checkOutVal = d.check_out
				? esc(d.check_out)
				: d.checkin_count === 1
				? `<span class="text-muted">${__("Single Check-In Only")}</span>`
				: `<span class="text-muted">${__("No Check-Out Record")}</span>`;
			const workHrsVal = d.working_hours
				? `<strong>${esc(d.working_hours)}</strong>`
				: `<span class="text-muted">-</span>`;

			let holidayRow = "";
			if (d.holiday) {
				const hlText = d.holiday.weekly_off
					? `${__("Weekly Off")}${d.holiday.description && d.holiday.description !== "Weekly Off" ? " - " + esc(d.holiday.description) : ""}`
					: esc(d.holiday.description || __("Holiday"));
				holidayRow = `
					<tr>
						<td class="text-muted" style="width:40%; padding:8px 10px;">${__("Holiday")}</td>
						<td style="padding:8px 10px;"><strong>${hlText}</strong></td>
					</tr>
				`;
			} else {
				holidayRow = `
					<tr>
						<td class="text-muted" style="width:40%; padding:8px 10px;">${__("Holiday")}</td>
						<td style="padding:8px 10px;"><span class="text-muted">${__("No")}</span></td>
					</tr>
				`;
			}

			let leaveSection = "";
			if (d.leave || status_abbr === "L") {
				const leaveType = d.leave && d.leave.leave_type ? esc(d.leave.leave_type) : `<span class="text-muted">${__("N/A")}</span>`;
				const postingDate = d.leave && d.leave.posting_date_formatted ? esc(d.leave.posting_date_formatted) : `<span class="text-muted">${__("N/A")}</span>`;
				const leaveAppLink = d.leave && d.leave.name
					? `<tr>
						<td class="text-muted" style="width:40%; padding:8px 10px;">${__("Leave Application")}</td>
						<td style="padding:8px 10px;"><a href="/app/leave-application/${encodeURIComponent(d.leave.name)}" target="_blank">${esc(d.leave.name)}</a></td>
					</tr>`
					: "";

				leaveSection = `
					<div style="margin-top:12px; border:1px solid #d1e7fd; background:#f4f9ff; border-radius:6px; overflow:hidden;">
						<div style="padding:8px 10px; font-weight:600; color:#1c64b0; border-bottom:1px solid #d1e7fd;">
							${__("Leave Details")}
						</div>
						<table class="table table-borderless" style="margin:0; font-size:13px;">
							<tr>
								<td class="text-muted" style="width:40%; padding:8px 10px;">${__("Type of Leave")}</td>
								<td style="padding:8px 10px;"><strong>${leaveType}</strong></td>
							</tr>
							<tr>
								<td class="text-muted" style="width:40%; padding:8px 10px;">${__("Posting Date")}</td>
								<td style="padding:8px 10px;"><strong>${postingDate}</strong></td>
							</tr>
							${leaveAppLink}
						</table>
					</div>
				`;
			}

			const attDocRow = d.attendance && d.attendance.name
				? `<tr>
					<td class="text-muted" style="width:40%; padding:8px 10px;">${__("Attendance Record")}</td>
					<td style="padding:8px 10px;"><a href="/app/attendance/${encodeURIComponent(d.attendance.name)}" target="_blank">${esc(d.attendance.name)}</a></td>
				</tr>`
				: "";

			const html = `
				<div style="padding: 4px 0;">
					<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px; padding-bottom:10px; border-bottom:1px solid var(--border-color);">
						<div>
							<div style="font-size:15px; font-weight:600;">${esc(d.employee_name)}</div>
							<div class="text-muted" style="font-size:12px;">${esc(d.employee)} &bull; ${esc(d.attendance_date_formatted)}</div>
						</div>
						<span style="padding:4px 10px; border-radius:12px; font-size:12px; font-weight:600; color:${statusColor}; border:1px solid ${statusColor};">
							${esc(statusLabel)}
						</span>
					</div>

					<div style="border:1px solid var(--border-color); border-radius:6px; overflow:hidden;">
						<table class="table table-bordered" style="margin:0; font-size:13px;">
							<tr>
								<td class="text-muted" style="width:40%; padding:8px 10px;">${__("Check IN")}</td>
								<td style="padding:8px 10px;"><strong>${checkInVal}</strong></td>
							</tr>
							<tr>
								<td class="text-muted" style="width:40%; padding:8px 10px;">${__("Check OUT")}</td>
								<td style="padding:8px 10px;"><strong>${checkOutVal}</strong></td>
							</tr>
							<tr>
								<td class="text-muted" style="width:40%; padding:8px 10px;">${__("Working Hours")}</td>
								<td style="padding:8px 10px;">${workHrsVal}</td>
							</tr>
							${holidayRow}
							${attDocRow}
						</table>
					</div>

					${leaveSection}
				</div>
			`;

			const dialog = new frappe.ui.Dialog({
				title: __("Attendance Details"),
				size: "small",
				fields: [
					{
						fieldtype: "HTML",
						fieldname: "details_html",
						options: html,
					},
				],
				primary_action_label: __("Close"),
				primary_action() {
					dialog.hide();
				},
			});
			dialog.show();
		},
	});
}
