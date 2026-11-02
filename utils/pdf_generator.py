"""
PDF Generator Utility
Generates a simple PDF report for demo assessment email attachments using Playwright.
"""

from playwright.async_api import async_playwright

async def generate_demo_pdf(app, results, uoc_code, demo_session_id, base_url=None, email=None):
    """
    Generate a formatted Assessment Report PDF document using a headless browser.

    Args:
        app: The Flask app context for rendering templates.
        results: Dictionary containing the evaluation data.
        uoc_code: String representing the Unit of Competency code.
        demo_session_id: UUID of the demo session.
        base_url: Optional base URL for absolute links (e.g. from request.host_url).
        email: Optional user email to pre-fill registration.

    Returns:
        bytes: The PDF file content as bytes, ready for email attachment.
    """
    from flask import render_template
    import datetime

    # Render the Jinja2 template into an HTML string
    with app.app_context():
        html_content = render_template(
            "demo_pdf_report.html",
            results=results,
            uoc_code=uoc_code,
            demo_session_id=demo_session_id,
            base_url=base_url or "",
            email=email or "",
            date=datetime.datetime.now().strftime("%Y-%m-%d")
        )

    # Launch Playwright to generate the PDF from HTML
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)
        
        try:
            await page.wait_for_load_state("networkidle", timeout=10000)
            await page.wait_for_selector(".chart-item[data-rendered='true']", timeout=10000)
        except Exception as e:
            import logging
            logging.warning(f"Wait for charts timed out or failed: {e}")
            await page.wait_for_timeout(2000)

        # Generate the PDF with generic A4 formatting
        pdf_bytes = await page.pdf(
            format="A4",
            landscape=True,
            margin={"top": "20px", "bottom": "20px", "left": "20px", "right": "20px"},
            print_background=True  # Important to show background colors like badges
        )
        await browser.close()
        
    return pdf_bytes

# async def generate_full_pdf(app, results, uoc_code): # Old function
#     """
#     Generate a formatted Assessment Report PDF document using a headless browser for the full validation.

#     Args:
#         app: The Flask app context for rendering templates.
#         results: Dictionary containing the evaluation data in the combined (flat) format.
#         uoc_code: String representing the Unit of Competency code.

#     Returns:
#         bytes: The PDF file content as bytes, ready for email attachment.
#     """
#     from flask import render_template
#     import datetime

#     # Render the Jinja2 template into an HTML string
#     with app.app_context():
#         html_content = render_template(
#             "assessment_pdf_report.html",
#             results=results,
#             uoc_code=uoc_code,
#             date=datetime.datetime.now().strftime("%Y-%m-%d")
#         )

#     # Launch Playwright to generate the PDF from HTML
#     async with async_playwright() as p:
#         browser = await p.chromium.launch(headless=True)
#         page = await browser.new_page()
#         await page.set_content(html_content)
        
#         try:
#             await page.wait_for_load_state("networkidle", timeout=10000)
#             await page.wait_for_selector(".chart-image", timeout=10000)
#         except Exception as e:
#             import logging
#             logging.warning(f"Wait for charts timed out or failed: {e}")
#             await page.wait_for_timeout(2000)

#         # Generate the PDF with generic A4 formatting
#         pdf_bytes = await page.pdf(
#             format="A4",
#             landscape=True,
#             margin={"top": "20px", "bottom": "20px", "left": "20px", "right": "20px"},
#             print_background=True 
#         )
#         await browser.close()
        
#     return pdf_bytes

# Updated pdf function for Email PDF Template
async def generate_full_pdf(app, results, uoc_code, document_meta=None):
    """
    Generate a formatted Assessment Report PDF document using a headless browser for the full validation.

    Args:
        app: The Flask app context for rendering templates.
        results: Dictionary containing the evaluation data in the combined (flat) format.
        uoc_code: String representing the Unit of Competency code.
        document_meta: Optional document metadata used by the PDF template.

    Returns:
        bytes: The PDF file content as bytes, ready for email attachment.
    """
    from flask import render_template
    import datetime
    import html
    import base64
    import mimetypes
    from pathlib import Path

    # Render the Jinja2 template into an HTML string
    document_meta = document_meta or {}
    if not document_meta.get("document_name") and (results.get("documents_validated") or results.get("document_name")):
        document_meta["document_name"] = results.get("documents_validated") or results.get("document_name")
    branding = document_meta.get("branding") or {}
    theme = branding.get("theme") or {}
    primary = theme.get("primary") or "#157ac2"
    secondary = theme.get("secondary") or "#0f2230"
    default_logo_path = Path(app.root_path) / "static" / "img" / "pdf_header_logo.png"
    logo_path = branding.get("logo_path")
    generated_date = datetime.datetime.now().strftime("%Y-%m-%d")

    def contrast_text_color(background_color: str) -> str:
        """Return black or white, whichever has better WCAG contrast."""
        value = str(background_color or "").strip().lstrip("#")
        if len(value) == 3:
            value = "".join(character * 2 for character in value)
        if len(value) != 6:
            return "#ffffff"
        try:
            rgb = [int(value[offset:offset + 2], 16) / 255 for offset in (0, 2, 4)]
        except ValueError:
            return "#ffffff"
        channels = [
            channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
            for channel in rgb
        ]
        luminance = 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
        return "#000000" if luminance > 0.179 else "#ffffff"

    primary_text_color = contrast_text_color(primary)
    secondary_text_color = contrast_text_color(secondary)

    def to_data_uri_from_file(file_path: Path) -> str:
        mime_type, _ = mimetypes.guess_type(str(file_path))
        mime_type = mime_type or "image/png"
        encoded = base64.b64encode(file_path.read_bytes()).decode("ascii")
        return f"data:{mime_type};base64,{encoded}"

    logo_src = None
    if isinstance(logo_path, str) and logo_path.startswith("data:"):
        logo_src = logo_path
    elif isinstance(logo_path, str) and logo_path.strip():
        candidate_path = Path(logo_path)
        if not candidate_path.is_absolute():
            candidate_path = Path(app.root_path) / logo_path.lstrip("/\\")
        if candidate_path.exists():
            logo_src = to_data_uri_from_file(candidate_path)
        elif logo_path.startswith(("http://", "https://")):
            logo_src = logo_path

    if not logo_src and default_logo_path.exists():
        logo_src = to_data_uri_from_file(default_logo_path)
    elif not logo_src:
        rto_fallback = Path(app.root_path) / "static" / "img" / "rto-header-logo.png"
        if rto_fallback.exists():
            logo_src = to_data_uri_from_file(rto_fallback)
        elif logo_path:
            logo_src = logo_path

    logo_html = (
        f'<img src="{html.escape(logo_src, quote=True)}" alt="Brand logo" '
        'style="max-width:180px; max-height:60px; width:auto; height:auto; object-fit:contain; object-position:left center; display:block;" />'
        if logo_src else ""
    )

    header_html = f"""
    <div style="font-family:'Segoe UI', Arial, sans-serif; width:100%; box-sizing:border-box; padding:4px 12px 0;">
        <table style="width:100%; border-collapse:collapse; border-bottom:3px solid {primary};">
            <tr>
                <td style="width:200px; padding:0 0 6px; vertical-align:middle;">{logo_html}</td>
                <td style="padding:0 12px 6px; vertical-align:middle;">
                    <div style="font-size:18px; font-weight:800; color:{primary}; margin-bottom:4px;">Validation Mapping Tool</div>
                    <div style="font-size:11px; color:#677487; line-height:1.35;">
                        This tool facilitates the mapping of assessment tools against relevant Unit of Competency and Assessment requirements.
                    </div>
                </td>
                <td style="width:170px; padding:0 0 6px; vertical-align:middle; text-align:right; font-size:10px; color:#8a95a5;">
                    <div style="font-weight:800; color:{secondary}; margin-bottom:2px;">Version : 1.1.0</div>
                    <div>Generated: {generated_date}</div>
                </td>
            </tr>
        </table>
    </div>
    """

    with app.app_context():
        html_content = render_template(
            "assessment_pdf_report.html",
            results=results,
            uoc_code=uoc_code,
            document=document_meta,
            date=generated_date,
            primary_text_color=primary_text_color,
            secondary_text_color=secondary_text_color
        )

    # Launch Playwright to generate the PDF from HTML
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)
        
        try:
            await page.wait_for_load_state("networkidle", timeout=10000)
            await page.wait_for_selector(".chart-item[data-rendered='true']", timeout=10000)
        except Exception as e:
            import logging
            logging.warning(f"Wait for charts timed out or failed: {e}")
            await page.wait_for_timeout(2000)

        # Generate the PDF with generic A4 formatting
        pdf_bytes = await page.pdf(
            format="A4",
            landscape=True,
            margin={"top": "150px", "bottom": "20px", "left": "20px", "right": "20px"},
            print_background=True,
            display_header_footer=True,
            header_template=header_html,
            footer_template="<div></div>"
        )
        await browser.close()
        
    return pdf_bytes
