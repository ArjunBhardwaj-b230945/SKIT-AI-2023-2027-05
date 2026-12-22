from typing import Any


def _escape_pdf_text(text: str) -> str:
    """Escape special characters and coerce to Latin-1 safe ASCII for PDF text strings."""
    cleaned = (
        str(text)
        .replace("₹", "INR ")
        .replace("—", "-")
        .replace("–", "-")
        .encode("latin-1", errors="replace")
        .decode("latin-1")
    )
    return cleaned.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_simple_pdf(title: str, subtitle: str, lines: list[str]) -> bytes:
    """
    Generate a standards-compliant multi-line PDF 1.4 document using pure Python
    (zero external binary dependencies). Supports automatic page breaks.
    """
    lines_per_page = 42
    pages_content: list[list[str]] = []

    if not lines:
        pages_content.append([])
    else:
        for i in range(0, len(lines), lines_per_page):
            pages_content.append(lines[i : i + lines_per_page])

    objects: list[bytes] = []

    # Object 1: Catalog
    # Object 2: Pages
    # Object 3: Helvetica Regular font
    # Object 4: Helvetica Bold font
    num_pages = len(pages_content)
    page_obj_ids = [5 + (i * 2) for i in range(num_pages)]

    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    kids_refs = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids_refs}] /Count {num_pages} >>\nendobj\n".encode("latin-1"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    objects.append(b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n")

    for page_idx, page_lines in enumerate(pages_content):
        page_id = 5 + (page_idx * 2)
        content_id = page_id + 1

        stream_cmds: list[str] = [
            "BT",
            "/F2 15 Tf",
            "50 755 Td",
            f"({_escape_pdf_text(title)}) Tj",
            "/F1 9 Tf",
            "0 -16 Td",
            f"({_escape_pdf_text(subtitle)}   |   Page {page_idx + 1} of {num_pages}) Tj",
            "0 -12 Td",
            "0 -8 Td",
            "/F1 10 Tf",
        ]

        for line in page_lines:
            is_heading = line.startswith("==") or line.startswith("[")
            if is_heading:
                stream_cmds.append("/F2 10.5 Tf")
                stream_cmds.append("0 -16 Td")
            else:
                stream_cmds.append("/F1 10 Tf")
                stream_cmds.append("0 -14 Td")
            stream_cmds.append(f"({_escape_pdf_text(line)}) Tj")

        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1")

        page_obj = (
            f"{page_id} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {content_id} 0 R >>\n"
            f"endobj\n"
        ).encode("latin-1")

        content_obj = (
            f"{content_id} 0 obj\n"
            f"<< /Length {len(stream_bytes)} >>\n"
            f"stream\n"
        ).encode("latin-1") + stream_bytes + b"\nendstream\nendobj\n"

        objects.append(page_obj)
        objects.append(content_obj)

    # Assemble PDF with accurate xref table
    pdf_parts: list[bytes] = [b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"]
    offsets: list[int] = [0]
    current_offset = len(pdf_parts[0])

    for obj in objects:
        offsets.append(current_offset)
        pdf_parts.append(obj)
        current_offset += len(obj)

    xref_start = current_offset
    total_objs = len(objects) + 1
    xref_lines = [f"xref\n0 {total_objs}\n", "0000000000 65535 f \n"]
    for off in offsets[1:]:
        xref_lines.append(f"{off:010d} 00000 n \n")

    trailer = (
        f"trailer\n<< /Size {total_objs} /Root 1 0 R >>\n"
        f"startxref\n{xref_start}\n%%EOF\n"
    )
    pdf_parts.append("".join(xref_lines).encode("latin-1"))
    pdf_parts.append(trailer.encode("latin-1"))
    return b"".join(pdf_parts)


def generate_itr_draft_pdf(thread_id: str, draft_itr1: dict[str, Any]) -> bytes:
    """Format a mapped ITR-1 draft dictionary into a downloadable PDF summary."""
    part_a = draft_itr1.get("part_a_general", {})
    part_b = draft_itr1.get("part_b_gross_total_income", {})
    part_c = draft_itr1.get("part_c_deductions_and_taxable_income", {})
    part_d = draft_itr1.get("part_d_tax_computation", {})

    lines = [
        "[PART A - GENERAL INFORMATION]",
        f"  Taxpayer Name      : {part_a.get('full_name', 'N/A')}",
        f"  PAN                : {part_a.get('pan', 'N/A')}",
        f"  Date of Birth      : {part_a.get('date_of_birth', 'N/A')}",
        f"  Assessment Year    : {draft_itr1.get('assessment_year', 'N/A')}",
        f"  Tax Regime Opted   : {str(part_a.get('regime_opted', 'new')).upper()}",
        "",
        "[PART B - GROSS TOTAL INCOME]",
        f"  B1 Gross Salary            : INR {part_b.get('b1_gross_salary', 0.0):,.2f}",
        f"  B2 Exempt Allowances (10)  : INR {part_b.get('b2_allowances_exempt_10', 0.0):,.2f}",
        f"  B4 Standard Deduction      : INR {part_b.get('b4_standard_deduction_16_ia', 0.0):,.2f}",
        f"  B5 Income Other Sources    : INR {part_b.get('b5_income_other_sources', 0.0):,.2f}",
        f"  Gross Total Income         : INR {part_b.get('b_gross_total_income', 0.0):,.2f}",
        "",
        "[PART C - DEDUCTIONS AND TAXABLE INCOME]",
        f"  C1 Section 80C             : INR {part_c.get('c1_section_80c', 0.0):,.2f}",
        f"  C2 Section 80CCD(1B)       : INR {part_c.get('c2_section_80ccd_1b', 0.0):,.2f}",
        f"  C3 Section 80D             : INR {part_c.get('c3_section_80d', 0.0):,.2f}",
        f"  C19 Total Chapter VI-A     : INR {part_c.get('c19_total_deductions', 0.0):,.2f}",
        f"  C20 Net Taxable Income     : INR {part_c.get('c20_total_taxable_income', 0.0):,.2f}",
        "",
        "[PART D - TAX COMPUTATION & VERIFICATION]",
        f"  D1 Tax on Total Income     : INR {part_d.get('d1_tax_on_total_income', 0.0):,.2f}",
        f"  D2 Rebate u/s 87A          : INR {part_d.get('d2_rebate_87a', 0.0):,.2f}",
        f"  D3 Marginal Relief         : INR {part_d.get('d3_marginal_relief', 0.0):,.2f}",
        f"  D4 Health & Ed Cess (4%)   : INR {part_d.get('d4_health_education_cess', 0.0):,.2f}",
        f"  D5 Total Tax Payable       : INR {part_d.get('d5_total_tax_payable', 0.0):,.2f}",
        f"  D10 Total Taxes Paid       : INR {part_d.get('d10_total_taxes_paid', 0.0):,.2f}",
        f"  D13 Refund Due             : INR {part_d.get('d13_refund_due', 0.0):,.2f}",
        f"  D14 Balance Tax Payable    : INR {part_d.get('d14_balance_tax_payable', 0.0):,.2f}",
        f"  Bank Account / IFSC        : {part_d.get('bank_account_number', 'N/A')} / {part_d.get('bank_ifsc', 'N/A')}",
    ]

    return build_simple_pdf(
        title="TaxSathi - Draft ITR-1 (Sahaj) Return Summary",
        subtitle=f"Pipeline Thread ID: {thread_id}",
        lines=lines,
    )


def generate_itr_receipt_pdf(filing: dict[str, Any]) -> bytes:
    """Format a finalized ITR filing into an official Acknowledgement Receipt PDF."""
    refund_or_payable = float(filing.get("refund_or_payable", 0.0))
    refund_label = "Refund Claimed" if refund_or_payable >= 0 else "Net Balance Payable"

    lines = [
        "[FILING ACKNOWLEDGEMENT DETAILS]",
        f"  Acknowledgement Number : {filing.get('acknowledgement_number', 'N/A')}",
        f"  Filing Status          : {str(filing.get('filing_status', 'submitted')).upper()}",
        f"  ITR Form Type          : {filing.get('itr_type', 'ITR-1')}",
        f"  PAN Number             : {filing.get('pan_number', 'N/A')}",
        f"  Assessment Year        : {filing.get('assessment_year', 'N/A')}",
        f"  Financial Year         : {filing.get('financial_year', 'N/A')}",
        f"  Submission Timestamp   : {filing.get('submission_timestamp', 'N/A')}",
        "",
        "[COMPUTED TAX SUMMARY]",
        f"  Gross Total Income     : INR {float(filing.get('gross_total_income', 0.0)):,.2f}",
        f"  Total Deductions       : INR {float(filing.get('total_deductions', 0.0)):,.2f}",
        f"  Net Taxable Income     : INR {float(filing.get('taxable_income', 0.0)):,.2f}",
        f"  Total Tax Payable      : INR {float(filing.get('total_tax_payable', 0.0)):,.2f}",
        f"  Total Taxes Paid       : INR {float(filing.get('taxes_paid', 0.0)):,.2f}",
        f"  {refund_label:<22} : INR {abs(refund_or_payable):,.2f}",
        "",
        "[E-VERIFICATION STATUS]",
        f"  Verification Mode      : {str(filing.get('verification_mode', 'aadhaar_otp')).upper()}",
        f"  Verification Status    : {str(filing.get('verification_status', 'verified')).upper()}",
        "",
        "This system-generated receipt confirms persistent recording in TaxSathi.",
    ]

    return build_simple_pdf(
        title="TaxSathi - ITR Filing Acknowledgement Receipt (ITR-V)",
        subtitle=f"ACK: {filing.get('acknowledgement_number', 'N/A')}",
        lines=lines,
    )
