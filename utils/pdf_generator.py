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

    # Render the Jinja2 template into an HTML string
    document_meta = document_meta or {}
    branding = document_meta.get("branding") or {}
    theme = branding.get("theme") or {}
    primary = theme.get("primary") or "#157ac2"
    secondary = theme.get("secondary") or "#0f2230"
    logo_path = branding.get("logo_path")
    generated_date = datetime.datetime.now().strftime("%Y-%m-%d")

    fallback_logo = f"""
    <svg width="132" height="82" viewBox="0 0 180 110" xmlns="http://www.w3.org/2000/svg" aria-label="Validation360 logo">
        <circle cx="52" cy="55" r="36" fill="none" stroke="{primary}" stroke-width="10" stroke-dasharray="168 64" stroke-linecap="round" transform="rotate(-30 52 55)" />
        <circle cx="52" cy="55" r="36" fill="none" stroke="{secondary}" stroke-width="10" stroke-dasharray="132 100" stroke-linecap="round" transform="rotate(145 52 55)" />
        <text x="52" y="52" text-anchor="middle" fill="{primary}" font-family="Segoe UI, sans-serif" font-size="18" font-weight="800">V360</text>
        <text x="52" y="71" text-anchor="middle" fill="{secondary}" font-family="Segoe UI, sans-serif" font-size="9" font-weight="700">RTO</text>
    </svg>
    """

    logo_html = (
        f'<img src="{html.escape(logo_path, quote=True)}" alt="Brand logo" '
        'style="width:132px; max-height:82px; object-fit:contain; object-position:left center; display:block;" />'
        if logo_path else fallback_logo
    )

    header_html = f"""
    <div style="font-family:'Segoe UI', Arial, sans-serif; width:100%; box-sizing:border-box; padding:4px 12px 0;">
        <table style="width:100%; border-collapse:collapse; border-bottom:3px solid {primary};">
            <tr>
                <td style="width:170px; padding:0 0 6px; vertical-align:middle;">{logo_html}</td>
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
            date=generated_date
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
