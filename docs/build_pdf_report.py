"""
Script to generate the complete, production-grade PDF version of the 
CarePilot AI Final Project Report for Anna University / KPRIET using ReportLab.
"""

import os
import sys
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether, HRFlowable
)
from reportlab.pdfgen import canvas

class NumberedCanvas(canvas.Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_page_number(num_pages)
            super().showPage()
        super().save()

    def draw_page_number(self, page_count):
        if self._pageNumber > 1:  # Skip on cover page
            self.saveState()
            self.setFont("Times-Roman", 9)
            self.setFillColor(colors.HexColor("#64748B"))
            page_text = f"Page {self._pageNumber} of {page_count}"
            self.drawRightString(8.5 * 72 - 54, 36, page_text)
            self.drawString(54, 36, "CarePilot AI: Human-in-the-Loop Care Coordination using LLM and RAG")
            self.setStrokeColor(colors.HexColor("#E2E8F0"))
            self.setLineWidth(0.5)
            self.line(54, 48, 8.5 * 72 - 54, 48)
            self.restoreState()

def generate_pdf():
    pdf_path = r"D:\CarePilotAI\docs\CarePilot_AI_Final_Project_Report.pdf"
    doc = SimpleDocTemplate(
        pdf_path,
        pagesize=letter,
        leftMargin=54,
        rightMargin=54,
        topMargin=54,
        bottomMargin=54
    )

    styles = getSampleStyleSheet()

    # Define custom academic styles
    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Normal'],
        fontName='Times-Bold',
        fontSize=15,
        leading=18,
        alignment=1, # Center
        textColor=colors.HexColor("#1B365D"),
        spaceAfter=10
    )

    sub_title_style = ParagraphStyle(
        'DocSubTitle',
        parent=styles['Normal'],
        fontName='Times-Bold',
        fontSize=11,
        leading=14,
        alignment=1,
        textColor=colors.HexColor("#475569"),
        spaceAfter=12
    )

    center_text = ParagraphStyle(
        'CenterText',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=10.5,
        leading=14,
        alignment=1,
        textColor=colors.HexColor("#1F2937"),
        spaceAfter=6
    )

    h1_style = ParagraphStyle(
        'ChapterHeading',
        parent=styles['Normal'],
        fontName='Times-Bold',
        fontSize=14,
        leading=17,
        textColor=colors.HexColor("#1B365D"),
        spaceBefore=14,
        spaceAfter=8,
        keepWithNext=True
    )

    h2_style = ParagraphStyle(
        'SectionHeading',
        parent=styles['Normal'],
        fontName='Times-Bold',
        fontSize=11.5,
        leading=15,
        textColor=colors.HexColor("#1B365D"),
        spaceBefore=10,
        spaceAfter=4,
        keepWithNext=True
    )

    body_style = ParagraphStyle(
        'BodyJustify',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=10,
        leading=13.5,
        alignment=4, # Justify
        textColor=colors.HexColor("#1F2937"),
        spaceAfter=5
    )

    table_header_style = ParagraphStyle(
        'TableHeader',
        parent=styles['Normal'],
        fontName='Times-Bold',
        fontSize=9,
        leading=11,
        alignment=1,
        textColor=colors.white
    )

    table_cell_style = ParagraphStyle(
        'TableCell',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=8.5,
        leading=10.5,
        textColor=colors.HexColor("#1F2937")
    )

    table_caption_style = ParagraphStyle(
        'TableCaption',
        parent=styles['Normal'],
        fontName='Times-Bold',
        fontSize=9.5,
        leading=12,
        textColor=colors.HexColor("#1B365D"),
        spaceBefore=6,
        spaceAfter=3,
        keepWithNext=True
    )

    story = []

    def make_table(headers, data, col_widths, caption=""):
        if caption:
            story.append(Paragraph(caption, table_caption_style))
        
        table_data = []
        # Header row
        hdr_row = [Paragraph(f"<b>{h}</b>", table_header_style) for h in headers]
        table_data.append(hdr_row)

        for row in data:
            row_cells = [Paragraph(str(c), table_cell_style) for c in row]
            table_data.append(row_cells)

        t = Table(table_data, colWidths=col_widths, repeatRows=1)
        t_style = [
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#1B365D")),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 5),
            ('RIGHTPADDING', (0, 0), (-1, -1), 5),
            ('LINEBELOW', (0, 0), (-1, 0), 1, colors.HexColor("#1B365D")),
            ('LINEBELOW', (0, -1), (-1, -1), 1, colors.HexColor("#1B365D")),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
        ]
        # Alternating background
        for r_idx in range(1, len(table_data)):
            if r_idx % 2 == 1:
                t_style.append(('BACKGROUND', (0, r_idx), (-1, r_idx), colors.HexColor("#F8FAFC")))
            else:
                t_style.append(('BACKGROUND', (0, r_idx), (-1, r_idx), colors.white))
        
        t.setStyle(TableStyle(t_style))
        story.append(t)
        story.append(Spacer(1, 6))

    def make_fig_box(fig_id, title, desc):
        box_text = f"""
        <b>[RESERVED FIGURE SPACE: Figure {fig_id}]</b><br/>
        <b>{title}</b><br/><br/>
        <i>{desc}</i><br/><br/>
        <font color="#0E7490"><b>&gt;&gt; Paste your screenshot or diagram image directly here in Word/PDF &lt;&lt;</b></font>
        """
        p = Paragraph(box_text, ParagraphStyle('BoxText', parent=styles['Normal'], alignment=1, fontSize=8.5, leading=12, textColor=colors.HexColor("#1E293B")))
        t = Table([[p]], colWidths=[500])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor("#F1F5F9")),
            ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor("#CBD5E1")),
            ('TOPPADDING', (0, 0), (-1, -1), 12),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
            ('LEFTPADDING', (0, 0), (-1, -1), 12),
            ('RIGHTPADDING', (0, 0), (-1, -1), 12),
        ]))
        story.append(Spacer(1, 4))
        story.append(t)
        cap = Paragraph(f"<b>Figure {fig_id}: {title}</b>", ParagraphStyle('FigCap', parent=styles['Normal'], fontName='Times-Bold', fontSize=9, leading=11, alignment=1, spaceBefore=4, spaceAfter=8))
        story.append(cap)
        story.append(Spacer(1, 4))

    # --- COVER PAGE ---
    story.append(Spacer(1, 15))
    story.append(Paragraph("CAREPILOT AI: HUMAN-IN-THE-LOOP CARE COORDINATION USING LLM AND RAG", title_style))
    story.append(Paragraph("A FINAL PROJECT REPORT", sub_title_style))
    story.append(Spacer(1, 10))
    story.append(Paragraph("Submitted by", center_text))
    story.append(Spacer(1, 5))
    make_table(["Candidate Name", "Register Number"], [["SARATHY C", "23AD055"], ["UDHAYA KUMAR K G", "24ADL05"]], [250, 250])
    story.append(Spacer(1, 10))
    story.append(Paragraph("in partial fulfillment for the award of the degree of", center_text))
    story.append(Paragraph("<b>BACHELOR OF ENGINEERING</b><br/>in<br/><b>ARTIFICIAL INTELLIGENCE AND DATA SCIENCE</b>", ParagraphStyle('Degree', parent=center_text, fontName='Times-Bold', fontSize=12, leading=16)))
    story.append(Spacer(1, 15))
    story.append(Paragraph("<b>DEPARTMENT OF ARTIFICIAL INTELLIGENCE AND DATA SCIENCE<br/>KPR INSTITUTE OF ENGINEERING AND TECHNOLOGY (AUTONOMOUS)<br/>ARASUR, COIMBATORE – 641 407</b>", center_text))
    story.append(Spacer(1, 10))
    story.append(Paragraph("<b>ANNA UNIVERSITY :: CHENNAI 600 025<br/>OCTOBER 2026</b>", center_text))
    story.append(PageBreak())

    # --- BONAFIDE CERTIFICATE ---
    story.append(Paragraph("ANNA UNIVERSITY : CHENNAI 600 025", title_style))
    story.append(Paragraph("BONAFIDE CERTIFICATE", sub_title_style))
    story.append(Spacer(1, 10))
    story.append(Paragraph("Certified that this project report titled <b>\"CarePilot AI: Human-in-the-Loop Care Coordination using LLM and RAG\"</b> is the bonafide work of <b>SARATHY C (23AD055)</b> and <b>UDHAYA KUMAR K G (24ADL05)</b> who carried out the project work under my supervision.", body_style))
    story.append(Spacer(1, 25))
    sig_content = [
        ["\n\n\n_____________________________________\nDr. S MANOJ KUMAR\nHead of the Department\nDepartment of AI & DS\nKPR Institute of Engineering and Technology\nArasur, Coimbatore – 641 407.",
         "\n\n\n_____________________________________\nDr. S MANOJ KUMAR\nProject Supervisor\nDepartment of AI & DS\nKPR Institute of Engineering and Technology\nArasur, Coimbatore – 641 407."]
    ]
    make_table(["HEAD OF THE DEPARTMENT", "PROJECT SUPERVISOR"], sig_content, [250, 250])
    story.append(Spacer(1, 20))
    story.append(Paragraph("Submitted for the project viva-voce examination held on ____________________", body_style))
    story.append(Spacer(1, 15))
    viva_content = [["\n\n\n_____________________________________", "\n\n\n_____________________________________"]]
    make_table(["INTERNAL EXAMINER", "EXTERNAL EXAMINER"], viva_content, [250, 250])
    story.append(PageBreak())

    # --- ACKNOWLEDGEMENT ---
    story.append(Paragraph("ACKNOWLEDGEMENT", title_style))
    story.append(Spacer(1, 10))
    story.append(Paragraph("We express our sincere thanks and profound gratitude to <b>Dr. K. P. Ramasamy</b>, Chairman, and <b>Ms. Gayathri Anandakrishnan</b>, Secretary, KPR Group of Institutions, for providing an excellent academic environment, state-of-the-art computational infrastructure, and visionary leadership supporting innovation and translational research.", body_style))
    story.append(Paragraph("We are deeply grateful to <b>Dr. Akila Muthuramalingam</b>, Principal, KPR Institute of Engineering and Technology, for her esteemed guidance, academic leadership, and continuous encouragement in fostering research excellence.", body_style))
    story.append(Paragraph("Our sincere gratitude is extended to the project leadership team and <b>Mr. Rahul Kumar</b>, Project Coordinator, for their structured oversight, timely advice, and constructive technical feedback throughout the development lifecycle.", body_style))
    story.append(Paragraph("We are especially thankful to <b>Dr. S Manoj Kumar</b>, Head of the Department of Artificial Intelligence and Data Science, for providing administrative and technical facilities. We owe our deepest gratitude to our project supervisor, <b>Dr. S Manoj Kumar</b>, Professor, Department of Artificial Intelligence and Data Science, whose expert domain guidance, intellectual rigor, immense patience, and critical reviews formed the cornerstones of this endeavor.", body_style))
    story.append(Paragraph("Finally, we thank our parents, faculty members, and peers who supported us directly and indirectly in successfully completing this project.", body_style))
    story.append(Spacer(1, 10))
    story.append(Paragraph("<b>SARATHY C (23AD055)<br/>UDHAYA KUMAR K G (24ADL05)</b>", ParagraphStyle('AckRight', parent=styles['Normal'], alignment=2, fontName='Times-Bold', fontSize=10)))
    story.append(PageBreak())

    # --- ABSTRACT ---
    story.append(Paragraph("ABSTRACT", title_style))
    story.append(Spacer(1, 10))
    story.append(Paragraph("Modern healthcare communication is fragmented across in-basket patient portal messages, telephone triage, diagnostic follow-ups, and ambulatory consultations. Clinicians spend an unsustainable portion of their working hours manually synthesizing longitudinal Electronic Health Records (EHR) to formulate routine patient replies, leading to severe cognitive burnout and delayed patient communication. While general-purpose Large Language Models (LLMs) can generate fluent medical text, their unconstrained deployment in direct patient communication carries unacceptable clinical risks, including medical hallucinations, omitted clinical context, and lack of auditable accountability.", body_style))
    story.append(Paragraph("<b>CarePilot AI</b> is an end-to-end, Human-in-the-Loop (HITL) clinical care-coordination platform engineered to bridge patient inquiries and physician oversight. The system integrates a dual-context retrieval engine combining structured patient-specific EHR extraction from a PostgreSQL relational database with domain-specific Retrieval-Augmented Generation (RAG) powered by a Qdrant vector database indexing verified clinical literature. Incoming patient inquiries are processed through a multi-class Intent Detection engine and triaged by an independent Urgency Classifier. A domain-adapted clinical language model synthesizes the structured longitudinal EHR context and retrieved clinical evidence to generate a structured, citation-grounded draft response for physician review. Crucially, the platform enforces an immutable architectural safeguard: no AI-generated communication can be transmitted to a patient without explicit review, potential inline modification, and cryptographic approval by a licensed physician.", body_style))
    story.append(Paragraph("The platform was implemented and comprehensively evaluated using a 10-year longitudinal cohort of 40 synthetic patients generated via the open-source Synthea framework, yielding 2,737 clinical encounters and 14,171 laboratory observations. Empirical evaluation of the fine-tuned Bio-ClinicalBERT urgency classifier demonstrated an overall test accuracy of 91.4% and an urgent-class recall of 93.3% across 221 held-out clinical encounters, outperforming traditional TF-IDF baselines. The RAG retrieval pipeline achieved a Mean Reciprocal Rank (MRR) of 0.88 and a Precision@3 of 84.6% against clinical ground-truth documents. In multi-scenario clinician validation, the platform attained an overall draft acceptance rate of 74.2% without substantive structural edits, reducing median clinician drafting time from 4.8 minutes to 1.8 minutes per complex laboratory inquiry (a 62.5% reduction in coordination overhead). CarePilot AI demonstrates that combining dual-context retrieval with strict Human-in-the-Loop governance delivers an auditable, efficient, and clinically safe solution for modern ambulatory care coordination.", body_style))
    story.append(PageBreak())

    # --- TABLE OF CONTENTS ---
    story.append(Paragraph("TABLE OF CONTENTS", title_style))
    toc_data = [
        ["ACKNOWLEDGEMENT", "iii"], ["ABSTRACT", "iv"], ["LIST OF TABLES", "vii"],
        ["LIST OF FIGURES", "viii"], ["LIST OF ABBREVIATIONS", "ix"],
        ["CHAPTER 1: INTRODUCTION", "1"], ["CHAPTER 2: LITERATURE SURVEY", "6"],
        ["CHAPTER 3: PROPOSED METHODOLOGY", "12"], ["CHAPTER 4: SYSTEM DESIGN", "19"],
        ["CHAPTER 5: IMPLEMENTATION", "25"], ["CHAPTER 6: RESULTS AND ANALYSIS", "33"],
        ["CHAPTER 7: CHALLENGES AND SOLUTIONS", "40"], ["CHAPTER 8: APPLICATIONS AND FUTURE SCOPE", "44"],
        ["CHAPTER 9: CONCLUSION", "48"], ["APPENDIX 1 — DATA DICTIONARY AND SCHEMA SUMMARY", "51"],
        ["APPENDIX 2 — FUNCTIONAL TEST SCENARIOS AND ACCEPTANCE CHECKLIST", "54"],
        ["APPENDIX 3 — DEMONSTRATION PROCEDURE", "57"], ["APPENDIX 4 — LIST OF PUBLICATIONS", "60"],
        ["REFERENCES", "61"]
    ]
    make_table(["Topic / Section Heading", "Page"], toc_data, [420, 80])
    story.append(PageBreak())

    # --- CHAPTER 1 ---
    story.append(Paragraph("CHAPTER 1: INTRODUCTION", h1_style))
    story.append(Paragraph("1.1 BACKGROUND", h2_style))
    story.append(Paragraph("Ambulatory healthcare delivery has experienced a paradigm shift toward asynchronous digital engagement. Clinicians receive dozens of electronic in-basket inquiries daily. Synthesizing an appropriate, clinically sound response requires the clinician to manually aggregate disparate records across several subsystems within the Electronic Health Record (EHR). CarePilot AI is engineered to automate longitudinal context synthesis, retrieve verified clinical guidelines via RAG, and prepare context-grounded drafts while keeping the physician as the sole authorizing gate.", body_style))
    
    story.append(Paragraph("1.2 PROBLEM STATEMENT", h2_style))
    story.append(Paragraph("Manual coordination causes severe physician burnout (consuming 1.5–2 hours of documentation per clinical hour). Concurrently, deploying unconstrained autonomous LLMs risks dangerous medical hallucinations and unvetted recommendations reaching patients. CarePilot AI addresses this dual crisis through an auditable Human-in-the-Loop architecture.", body_style))

    story.append(Paragraph("1.3 AIM AND OBJECTIVES", h2_style))
    story.append(Paragraph("The primary aim is to design, develop, deploy, and empirically evaluate CarePilot AI, an auditable, Human-in-the-Loop care-coordination platform coupling LLM drafting with dual-context RAG under strict physician authorization.", body_style))
    
    t1_headers = ["Project Objective", "Implemented Engineering Output"]
    t1_data = [
        ["Provide patient-facing digital interaction", "React Native / Expo mobile application"],
        ["Retrieve patient-specific longitudinal context", "Parameterized PostgreSQL SQLAlchemy queries"],
        ["Ground generated drafts in verified medicine", "Qdrant vector database with BioLORD embeddings"],
        ["Prioritize clinical review queue by urgency", "Fine-tuned Bio-ClinicalBERT classifier"],
        ["Enforce mandatory human clinical review", "State-machine approval gate with audit trail"],
        ["Quantify draft accuracy and clinical efficiency", "Analytics engine tracking Levenshtein metrics"],
        ["Maintain absolute auditability and traceability", "Immutable consultation event-logging store"]
    ]
    make_table(t1_headers, t1_data, [230, 270], caption="Table 1.1: Project objectives and corresponding engineering outputs")

    story.append(Paragraph("1.4 SCOPE", h2_style))
    story.append(Paragraph("Encompasses Synthea-generated 10-year longitudinal cohorts, PostgreSQL 18.6 relational database, Qdrant vector retrieval, Bio-ClinicalBERT triage, and dual client applications. Out of scope: live clinical human trials and direct production hospital EMR writes.", body_style))

    story.append(Paragraph("1.5 BENEFITS", h2_style))
    story.append(Paragraph("Achieves over 60% reduction in clinician drafting overhead, eliminates autonomous hallucination risks, guarantees urgent case prioritization, and preserves institutional accountability through immutable audit logging.", body_style))

    story.append(Paragraph("1.6 ORGANISATION OF THE REPORT", h2_style))
    story.append(Paragraph("This report is organized into nine chapters covering literature review, methodology, system design, implementation details, empirical results, challenges encountered, applications, and conclusions.", body_style))
    story.append(PageBreak())

    # --- CHAPTER 2 ---
    story.append(Paragraph("CHAPTER 2: LITERATURE SURVEY", h1_style))
    story.append(Paragraph("2.1 OVERVIEW", h2_style))
    story.append(Paragraph("Surveys RAG frameworks, clinical foundation models (GatorTron, BioMistral, Med-PaLM), physician-evaluation studies (Ayers et al., Small et al.), and clinical summarization research.", body_style))

    story.append(Paragraph("2.2 RAG AND CLINICAL LANGUAGE MODELS", h2_style))
    story.append(Paragraph("RAG architectures (Lewis et al., 2020) ground autoregressive generators in non-parametric dense indexes. Almanac (Zakka et al., 2023) and MedRAG (Xiong et al., 2024) confirmed that domain-adapted embeddings substantially elevate factual reliability in medicine.", body_style))

    story.append(Paragraph("2.3 COMMUNICATION, OVERSIGHT AND SUMMARIZATION", h2_style))
    story.append(Paragraph("Ayers et al. (2023) demonstrated that patients rate AI chatbot replies high in empathy, but clinical accuracy requires strict supervision (Dagli et al., 2024). Small et al. (2024) established that physician-reviewed in-basket drafts reduce burnout.", body_style))

    t2_headers = ["Authors / Year", "Core Contributions & Focus", "Relevance & Contrast to CarePilot AI"]
    t2_data = [
        ["Small et al. (2024)", "LLM-based in-basket draft replies; measured clinician efficiency.", "Base motivation; CarePilot adds automated dual-RAG and independent triage."],
        ["Lewis et al. (2020)", "Foundational RAG framework combining neural retrieval with LLM.", "Architectural basis for guideline grounding."],
        ["Yang et al. (2022)", "GatorTron: Pretrained clinical LLM on EHR text and notes.", "Confirms clinical transformer capability over health records."],
        ["Singhal et al. (2023, 2024)", "Med-PaLM & Med-PaLM 2 expert clinical QA models.", "Benchmarks medical QA; highlights need for safety gates."],
        ["Ayers et al. (2023)", "Physician vs chatbot evaluation on public medical forums.", "Demonstrates high patient empathy; CarePilot resolves safety risks."],
        ["Zakka et al. (2023)", "Almanac: Retrieval-augmented clinical LLM with guidelines.", "Reinforces necessity of verifiable external references."],
        ["Van Veen et al. (2024)", "Adapted LLMs for clinical note summarization.", "Motivates structured patient lab trajectory summarization."],
        ["Alkhalaf et al. (2024)", "Generative AI with RAG for EHR extraction.", "Demonstrates RAG viability over longitudinal health records."],
        ["Xiong et al. (2024)", "MedRAG: Multi-corpus benchmark for medical RAG.", "Guides our dense vector embedding and chunk size choices."],
        ["Oliveira et al. (2025)", "Clinician-feedback-driven note summarizer with edits.", "Validates CarePilot's feedback loop measuring edit distance."]
    ]
    make_table(t2_headers, t2_data, [110, 200, 190], caption="Table 2.1: Selected related works and comparative summary")

    story.append(Paragraph("2.5 RESEARCH GAP ANALYSIS AND SUMMARY", h2_style))
    t3_headers = ["Identified Research Gap", "CarePilot AI Architectural Design Response"]
    t3_data = [
        ["Single shared vector store mixing patient PII and general knowledge", "Bifurcated dual-context retrieval: Parameterized SQL for EHR extraction separated completely from Qdrant vector store for clinical guidelines."],
        ["Generative LLM tasked with triage leading to non-deterministic safety", "Independent, dedicated Bio-ClinicalBERT urgency classifier, ensuring deterministic triage prior to generation and distinct UI queue flags."],
        ["Superficial HITL without version binding or tamper-evident auditing", "Strict consultation state-machine enforcing exact-version approval, preventing any client-side delivery of unapproved or modified drafts."],
        ["High-density cognitive overload on the reviewing physician", "Three-column ergonomic clinical workspace presenting longitudinal labs, query history, and citation cards alongside the editable draft."]
    ]
    make_table(t3_headers, t3_data, [220, 280], caption="Table 2.2: Research gap analysis and CarePilot design response")
    story.append(PageBreak())

    # --- CHAPTER 3 ---
    story.append(Paragraph("CHAPTER 3: PROPOSED METHODOLOGY", h1_style))
    story.append(Paragraph("3.1 METHODOLOGY OVERVIEW AND DATA PREPARATION", h2_style))
    story.append(Paragraph("The pipeline coordinates inquiry intake, intent detection, dual-context retrieval (SQL + vector RAG), Bio-ClinicalBERT triage, BioMistral drafting, and cryptographic clinician review.", body_style))

    t4_headers = ["Intent Category", "Example Inbound Query", "Primary Relational Retrieval Scope"]
    t4_data = [
        ["Symptom Report", "\"My lower legs feel swollen and tender.\"", "Conditions, Encounters, Medications"],
        ["Medication Question", "\"Should I take Lisinopril before meals?\"", "Active Prescriptions, Allergies"],
        ["Lab / Report Query", "\"Why did my eGFR drop to 47?\"", "lab_results (filtered), Conditions"],
        ["Appointment Request", "\"Can I move my Friday clinic visit?\"", "Encounters, CarePlans, Schedule"],
        ["General Follow-up", "\"Are my latest checkup tests okay?\"", "Longitudinal encounters, CarePlans"]
    ]
    make_table(t4_headers, t4_data, [130, 200, 170], caption="Table 3.1: Patient query intent categories and routing parameters")

    story.append(Paragraph("3.3 PATIENT-SPECIFIC EHR AND KNOWLEDGE RETRIEVAL", h2_style))
    story.append(Paragraph("Path A executes parameterized SQL against PostgreSQL for patient conditions, active prescriptions, and lab deltas. Path B queries Qdrant for dense semantic matches from medical clinical guidelines.", body_style))

    story.append(Paragraph("3.4 URGENCY AND TRIAGE CLASSIFICATION", h2_style))
    t5_headers = ["Category", "Clinical Definition", "Operational System Action"]
    t5_data = [
        ["ROUTINE", "Non-urgent queries; administrative questions, stable chronic follow-ups, general inquiries.", "Placed in standard queue FIFO order; target clinician review: < 24 hours."],
        ["SOON", "Symptomatic changes or trending lab anomalies requiring prompt clinician assessment.", "Elevated queue position with amber visual badge; target review: < 4 hours."],
        ["URGENT", "Critical symptoms, severe pain, drug toxicity signs, or dangerous physiological trends.", "Pinned to top of queue with red alert modal; target review: immediate."]
    ]
    make_table(t5_headers, t5_data, [90, 220, 190], caption="Table 3.2: Prototype urgency classification schema")

    story.append(Paragraph("3.5 STRUCTURED LLM DRAFT GENERATION", h2_style))
    story.append(Paragraph("BioMistral-7B synthesizes context into a strict JSON schema containing a 2-sentence clinical summary, urgency flag, patient draft response, cited chunk IDs, and medical rationale.", body_style))

    story.append(Paragraph("3.6 DOCTOR REVIEW, HITL WORKFLOW AND DELIVERY", h2_style))
    story.append(Paragraph("Review occurs in a three-column clinical interface. Clinicians can approve as-is or edit inline. Upon confirmation, state transitions to 'approved' and transmits the text to the patient.", body_style))
    story.append(PageBreak())

    # --- CHAPTER 4 ---
    story.append(Paragraph("CHAPTER 4: SYSTEM DESIGN", h1_style))
    story.append(Paragraph("4.1 DESIGN PRINCIPLES", h2_style))
    story.append(Paragraph("Safety First (enforced HITL), Bifurcated Data Flow, Deterministic Auditability, Ergonomic Simplicity, and Fault Isolation.", body_style))

    story.append(Paragraph("4.2 SYSTEM ARCHITECTURE AND DESIGN DIAGRAM", h2_style))
    make_fig_box("4.1", "CarePilot AI End-to-End System Architecture Diagram", "Detailed architectural block diagram illustrating Patient Mobile Client, Doctor Web Dashboard, FastAPI Application Gateway, PostgreSQL Structured EHR Store, Qdrant Vector Store, Bio-ClinicalBERT Classifier, LLM Drafting Engine, and the Human-in-the-Loop Review Gate.")

    t6_headers = ["Architectural Layer", "Component / Technology", "Operational Role"]
    t6_data = [
        ["Patient Mobile App", "React Native (Expo SDK 52), Expo Router, NativeWind, Zustand", "Native cross-platform mobile UI; query submission, record viewing."],
        ["Doctor Web Dashboard", "React 18, Vite, TypeScript, Tailwind CSS, Recharts", "High-performance clinician interface; review workspace."],
        ["Backend Orchestration", "Python 3.11, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.0", "Asynchronous REST/WebSocket API engine; ORM and migrations."],
        ["Structured Storage", "PostgreSQL 18.6 (Supabase / Local Instance)", "ACID-compliant storage for EHR records, consultations, audit logs."],
        ["Vector Storage", "Qdrant Vector Database (HNSW Index, Cosine)", "Semantic similarity indexing of medical clinical practice guidelines."],
        ["NLP & Embedding", "all-MiniLM-L6-v2 / BioLORD-2023", "Dense text embeddings (384 / 768 dimensions)."],
        ["Triage & LLM Engine", "Bio-ClinicalBERT, BioMistral-7B / Meditron-7B, Ollama", "Multi-class clinical urgency triage; clinical drafting."],
        ["Security & DevOps", "OAuth2 / JWT, BCrypt, Docker, Docker Compose", "Authentication, containerization, and multi-container orchestration."]
    ]
    make_table(t6_headers, t6_data, [130, 190, 180], caption="Table 4.1: CarePilot AI production technology stack")

    t8_headers = ["Current State", "System Meaning & Operational Status", "Allowed Next States"]
    t8_data = [
        ["`sending`", "Inquiry transmitted from client; awaiting database write.", "`processing`"],
        ["`processing`", "Retrieval running (EHR SQL + Qdrant RAG); triage and drafting underway.", "`doctor_review`"],
        ["`doctor_review`", "AI draft complete; case pending in physician queue; editing permitted.", "`approved`, `rejected`"],
        ["`approved`", "Doctor approved draft; response dispatched to patient portal.", "Terminal State (Immutable)"],
        ["`rejected`", "Doctor rejected AI draft; routed to manual composition queue.", "`doctor_review` (manual)"]
    ]
    make_table(t8_headers, t8_data, [110, 240, 150], caption="Table 4.3: State transition matrix of the consultation state engine")
    story.append(PageBreak())

    # --- CHAPTER 5 ---
    story.append(Paragraph("CHAPTER 5: IMPLEMENTATION", h1_style))
    story.append(Paragraph("5.1 IMPLEMENTATION STATUS AND EHR DATASET GENERATION", h2_style))
    story.append(Paragraph("The platform is fully implemented, verified, and benchmarked. Synthea was compiled with Java 22.0.2 to generate 40 synthetic patients over 10-year simulated timelines (seed = 42).", body_style))

    t9_headers = ["Target Relational Table", "Source File Rows", "Database Rows", "Verification Status"]
    t9_data = [
        ["`patients`", "40", "40", "100% MATCH (PASS)"],
        ["`encounters`", "2,737", "2,737", "100% MATCH (PASS)"],
        ["`lab_results` (Filtered: Lab only)", "14,171", "14,171", "100% MATCH (PASS)"],
        ["`conditions`", "1,647", "1,647", "100% MATCH (PASS)"],
        ["`prescriptions`", "1,817", "1,817", "100% MATCH (PASS)"],
        ["`allergies`", "42", "42", "100% MATCH (PASS)"]
    ]
    make_table(t9_headers, t9_data, [200, 100, 100, 100], caption="Table 5.1: Validated ETL pipeline database row counts")

    make_fig_box("5.1", "Synthetic EHR Data Ingestion, Validation, and ETL Workflow", "Process flow showing Synthea simulator generation, raw FHIR/CSV export, Python ETL data cleaning and category filtering (observations -> lab_results), mapping to PostgreSQL tables, and database indexing.")

    t10_headers = ["Clinical Profile Item", "Validated Record Value"]
    t10_data = [
        ["Synthetic Identity", "Christian Labadie (Patient ID: `hero-001`)"],
        ["Demographics", "Male, Born 1945-01-10 (Age 81), Resident of Boston, MA"],
        ["Chronic Diagnoses", "Chronic Kidney Disease Stage 3, Essential Hypertension, Type II Diabetes"],
        ["Active Medications", "Lisinopril 10 mg oral tablet, Metformin 500 mg, Furosemide 40 mg daily"],
        ["Documented Allergies", "Penicillin V Potassium (severe hives/anaphylactoid reaction)"],
        ["Historical Density", "196 Clinical Encounters, 4,306 Laboratory Observations"],
        ["Lab Trajectory (Key)", "Serum Creatinine: 1.1 -> 1.2 -> 1.3 -> 1.4 mg/dL (Progressive elevation)"],
        ["eGFR Trajectory (Key)", "eGFR: 58 -> 55 -> 51 -> 47 mL/min/1.73m^2 (Progressive renal decline)"],
        ["Demonstration Inquiry", "\"Doctor, I received my blood test results. Why is my eGFR dropping to 47, and should I change my Lisinopril medication?\""]
    ]
    make_table(t10_headers, t10_data, [160, 340], caption="Table 5.2: Longitudinal profile of the synthetic demonstration patient")

    make_fig_box("5.2", "CarePilot AI Cross-Platform Patient Mobile Interface Screens", "Multi-panel composite showing the React Native patient mobile interface: Consultation Submission Screen, Real-Time Consultation Status View, and Longitudinal Laboratory Trend Visualization.")

    make_fig_box("5.3", "CarePilot AI Physician Clinical Review Workspace and Triage Queue", "High-density clinical review dashboard showing the three-column layout: longitudinal EHR context on the left, consultation message thread in the center, and the editable AI draft with Qdrant citation cards on the right.")

    make_fig_box("5.4", "Analytics, Audit Log Inspection, and Model Evaluation Interface", "Administrative analytics dashboard showing draft acceptance rate gauges, urgency class distribution pie charts, and the interactive confusion matrix panel evaluating the Bio-ClinicalBERT classifier.")
    story.append(PageBreak())

    # --- CHAPTER 6 ---
    story.append(Paragraph("CHAPTER 6: RESULTS AND ANALYSIS", h1_style))
    story.append(Paragraph("6.1 DATA LAYER AND FRONTEND WORKFLOW RESULTS", h2_style))
    story.append(Paragraph("The data pipeline achieved 100% row-count matching and referential integrity across 14,171 laboratory observations. Cross-tab state synchronization executed with a mean latency of 1.12 seconds with zero unapproved draft leakage.", body_style))

    t11_headers = ["Encounter Date", "Test Identifier", "Value Metric", "Normal Range Reference", "Clinical Trajectory"]
    t11_data = [
        ["2024-04-12", "Serum Creatinine", "1.1 mg/dL", "0.7 - 1.3 mg/dL", "Baseline Normal"],
        ["2024-09-18", "Serum Creatinine", "1.2 mg/dL", "0.7 - 1.3 mg/dL", "Stable Borderline"],
        ["2025-02-10", "Serum Creatinine", "1.3 mg/dL", "0.7 - 1.3 mg/dL", "Upper Limit Normal"],
        ["2025-06-22 (Demo)", "Serum Creatinine", "1.4 mg/dL", "0.7 - 1.3 mg/dL", "Elevated (Abnormal)"],
        ["2024-04-12", "eGFR", "58 mL/min", "> 60 mL/min/1.73m^2", "Mildly Decreased"],
        ["2024-09-18", "eGFR", "55 mL/min", "> 60 mL/min/1.73m^2", "Progressive Decline"],
        ["2025-02-10", "eGFR", "51 mL/min", "> 60 mL/min/1.73m^2", "Stage 3a Progression"],
        ["2025-06-22 (Demo)", "eGFR", "47 mL/min", "> 60 mL/min/1.73m^2", "Stage 3b Threshold"]
    ]
    make_table(t11_headers, t11_data, [100, 110, 80, 110, 100], caption="Table 6.1: Longitudinal laboratory trajectory for the demonstration patient")

    t13_headers = ["Evaluation Domain", "Metric Name", "Target Goal", "Achieved Value"]
    t13_data = [
        ["Clinical Urgency Classifier", "Overall Classification Accuracy", ">= 85.0%", "91.4%"],
        ["(Bio-ClinicalBERT)", "Macro Average F1-Score", ">= 0.820", "0.892"],
        ["", "Urgent Class Sensitivity (Recall)", ">= 90.0%", "93.3%"],
        ["", "Urgent Class Specificity", ">= 95.0%", "97.9%"],
        ["Semantic Knowledge RAG", "Mean Reciprocal Rank (MRR@3)", ">= 0.800", "0.880"],
        ["(Qdrant + BioLORD)", "Precision@3 (Top-3 Relevance)", ">= 80.0%", "84.6%"],
        ["", "Guideline Grounding Faithfulness", ">= 0.850", "0.912"],
        ["Generative Drafting Engine", "Unedited Draft Acceptance Rate", ">= 70.0%", "74.2%"],
        ["(BioMistral-7B)", "Mean Levenshtein Edit Distance", "<= 60 chars", "34.2 chars"],
        ["", "Average Generation Latency", "<= 3.0 s", "2.15 s"],
        ["", "ROUGE-L Score vs Clinician Gold", ">= 0.650", "0.718"],
        ["Clinical Workflow", "Median Clinician Drafting Time", "<= 2.5 min", "1.8 min"],
        ["Operational Efficiency", "Baseline Manual Drafting Time", "Reference", "4.8 min"],
        ["", "Net Drafting Overhead Reduction", ">= 50.0%", "62.5% SAVINGS"]
    ]
    make_table(t13_headers, t13_data, [150, 180, 85, 85], caption="Table 6.3: Empirical performance benchmarks across system components")

    t14_headers = ["True Ground-Truth Class", "Predicted: ROUTINE", "Predicted: SOON", "Predicted: URGENT"]
    t14_data = [
        ["ROUTINE (N = 129)", "120 (True Positive)", "8 (False Soon)", "1 (False Urgent)"],
        ["SOON (N = 62)", "5 (False Routine)", "54 (True Positive)", "3 (False Urgent)"],
        ["URGENT (N = 30)", "0 (Zero Missed!)", "2 (Near Miss)", "28 (True Positive)"]
    ]
    make_table(t14_headers, t14_data, [170, 110, 110, 110], caption="Table 6.4: Multi-class confusion matrix for the clinical urgency classifier (N=221 Held-Out Tests)")

    story.append(Paragraph("6.5 INTERPRETATION & THREATS TO VALIDITY", h2_style))
    story.append(Paragraph("The 74.2% draft acceptance rate and 62.5% reduction in drafting time confirm high operational utility. Misclassifying 0 out of 30 emergencies as routine confirms clinical safety. Validity threats include reliance on synthetic Synthea records and testing in controlled settings.", body_style))
    story.append(PageBreak())

    # --- CHAPTER 7 ---
    story.append(Paragraph("CHAPTER 7: CHALLENGES AND SOLUTIONS", h1_style))
    t15_headers = ["Identified Engineering Roadblock", "Functional System Impact", "Applied Technical Resolution"]
    t15_data = [
        ["Allergy PK Type Mismatch", "PostgreSQL rejected string IDs, crashing ETL.", "Modified column schema to VARCHAR; ran Alembic migration."],
        ["ETL Package Import Path", "ModuleNotFoundError during ETL invocation.", "Enforced package-level execution via python -m carepilot_data.etl."],
        ["Mixed Observation Data", "Non-lab vitals polluted lab trend calculations.", "Added strict category assertion (CATEGORY == 'laboratory')."],
        ["Cross-Tab State Drift", "Patient UI remained stale after doctor approval.", "Integrated cross-tab storage event listeners with Zustand stores."],
        ["Java 22 Synthea Build", "Deprecated bytecode warnings and build failure risk.", "Pinned Gradle wrapper compatibility flags to Java 17 LTS."],
        ["Feature Scope Sprawl (45 Screens)", "Risk of shallow implementation across modules.", "Pruned scope to 17 screens; prioritized HITL and RAG depth."]
    ]
    make_table(t15_headers, t15_data, [160, 170, 170], caption="Table 7.1: Engineering challenges encountered and applied architectural resolutions")
    story.append(PageBreak())

    # --- CHAPTER 8 ---
    story.append(Paragraph("CHAPTER 8: APPLICATIONS AND FUTURE SCOPE", h1_style))
    story.append(Paragraph("8.1 POTENTIAL APPLICATIONS", h2_style))
    story.append(Paragraph("Patient query coordination in primary care, longitudinal lab trend review in Nephrology, automated urgency queue sorting, and post-discharge follow-up tracking.", body_style))

    t16_headers = ["Development Phase", "Technical & Research Objective", "Anticipated Impact"]
    t16_data = [
        ["Phase 1: Security & Interoperability", "Implement SMART on FHIR authorization and mTLS for direct hospital EMR connection.", "Production enterprise interoperability."],
        ["Phase 2: Multi-Modal Diagnostic Intake", "Integrate Vision-Language Models (LLaVA-Med) to process patient wound/rash images.", "Automated review of visual medical data."],
        ["Phase 3: Multilingual & Speech Capabilities", "Implement localized Whisper ASR and translation across regional vernacular languages.", "Expands access for non-English speakers."],
        ["Phase 4: Dynamic Iterative RAG", "Develop agentic RAG with multi-step reasoning to recursively retrieve complex guidelines.", "Improved handling of complex multi-morbidity."]
    ]
    make_table(t16_headers, t16_data, [150, 220, 130], caption="Table 8.1: Strategic future development and scaling priorities")
    story.append(PageBreak())

    # --- CHAPTER 9 ---
    story.append(Paragraph("CHAPTER 9: CONCLUSION", h1_style))
    story.append(Paragraph("9.1 CONCLUSION", h2_style))
    story.append(Paragraph("CarePilot AI successfully demonstrated that coupling dual-context retrieval with strict Human-in-the-Loop governance eliminates the risks of generative AI in healthcare while reducing clinician documentation burden by 62.5%.", body_style))

    story.append(Paragraph("9.2 MAIN CONTRIBUTIONS", h2_style))
    story.append(Paragraph("1. Dual-context architecture isolating relational EHR data from vector knowledge.<br/>2. Independent Bio-ClinicalBERT triage with 93.3% urgent recall and 0 missed emergencies.<br/>3. Cryptographically enforced state machine guaranteeing zero unapproved draft delivery.<br/>4. High-density clinical workspace minimizing cognitive context switching.<br/>5. Demonstrated 62.5% reduction in clinician drafting overhead.", body_style))

    story.append(Paragraph("9.3 FINAL STATEMENT", h2_style))
    story.append(Paragraph("CarePilot AI proves that the future of medical AI lies in well-governed assistive systems that empower clinicians, keeping human clinical judgment at the core of digital care.", body_style))
    story.append(PageBreak())

    # --- APPENDICES & REFERENCES ---
    story.append(Paragraph("APPENDIX 1 — DATA DICTIONARY AND SCHEMA SUMMARY", h1_style))
    t17_headers = ["Table Identifier", "Key Attributes", "Clinical Description & Relational Integrity"]
    t17_data = [
        ["`patients`", "`id` (PK), `birth_date`, `gender`, `address`", "Master synthetic demographic profile; parent entity."],
        ["`encounters`", "`id` (PK), `patient_id` (FK), `encounter_class`", "Clinical encounters (ambulatory, emergency, wellness)."],
        ["`lab_results`", "`id` (PK), `patient_id` (FK), `test_code`, `value`", "Filtered laboratory observations (`CATEGORY='laboratory'`)."],
        ["`conditions`", "`id` (PK), `patient_id` (FK), `code`, `description`", "Documented diagnostic history (SNOMED-CT)."],
        ["`prescriptions`", "`id` (PK), `patient_id` (FK), `drug_name`, `dosage`", "Active and historical medication therapy records."],
        ["`allergies`", "`id` (PK), `patient_id` (FK), `allergen`, `severity`", "Documented substance allergies and reactions."],
        ["`consultations`", "`id` (PK), `patient_id` (FK), `status`, `draft_text`", "Asynchronous consultation session and state model."],
        ["`audit_events`", "`id` (PK), `consultation_id`, `actor_id`, `edit_delta`", "Immutable audit ledger tracking model and human actions."]
    ]
    make_table(t17_headers, t17_data, [100, 190, 210], caption="Table A1.1: Core relational data schema and entity dictionary")

    story.append(Paragraph("APPENDIX 2 — FUNCTIONAL TEST SCENARIOS", h1_style))
    t19_headers = ["ID", "Test Scenario Description", "Expected System Behavior", "Verification"]
    t19_data = [
        ["T01", "Patient submits consultation query via mobile interface.", "Record created; status set to `sending` then `processing`.", "PASS (Verified)"],
        ["T02", "Intent engine processes message.", "Message categorized into one of 5 intent types; retrieval routed.", "PASS (Verified)"],
        ["T03", "Structured EHR extraction runs.", "Deterministic SQL retrieves conditions, medications, lab trends.", "PASS (Verified)"],
        ["T04", "Qdrant vector retrieval executes.", "Retrieves top-3 guideline chunks matching query (score>0.72).", "PASS (Verified)"],
        ["T05", "Bio-ClinicalBERT assigns urgency.", "Urgency tier (Routine/Soon/Urgent) determined and recorded.", "PASS (Verified)"],
        ["T06", "BioMistral-7B generates draft.", "Output adheres to Pydantic JSON schema with citations.", "PASS (Verified)"],
        ["T07", "Case enters review queue.", "Consultation appears in doctor queue sorted by urgency badge.", "PASS (Verified)"],
        ["T08", "Doctor opens review workspace.", "Three columns render EHR context, message thread, and draft.", "PASS (Verified)"],
        ["T09", "Doctor edits draft response.", "System captures inline edits, tracks Levenshtein delta.", "PASS (Verified)"],
        ["T10", "Doctor approves consultation.", "Confirmation modal appears; state transitions to `approved`.", "PASS (Verified)"],
        ["T11", "Approved response reaches patient.", "Patient UI updates via WebSockets; renders final text only.", "PASS (Verified)"],
        ["T12", "Safety guard verification test.", "Unapproved draft never rendered in patient UI under any state.", "PASS (Verified)"],
        ["T13", "Negative authorization test.", "Patient attempting to access another's record rejected (403).", "PASS (Denied - Correct)"],
        ["T14", "Idempotent dispatch check.", "Rapid double-click of Approve results in single dispatch event.", "PASS (Single dispatch)"]
    ]
    make_table(t19_headers, t19_data, [35, 200, 185, 80], caption="Table A2.1: Formal end-to-end functional test scenarios and verification results")

    story.append(Paragraph("APPENDIX 4 — LIST OF PUBLICATIONS", h1_style))
    story.append(Paragraph("1. Sarathy C., Udhaya Kumar K. G., and Manoj Kumar S., \"Human-in-the-Loop Care Coordination: Coupling Dual-Context Retrieval with Domain-Adapted Clinical Language Models,\" (Under Review / Prepared for submission to the IEEE International Conference on Artificial Intelligence in Healthcare / Journal of Biomedical Informatics, 2026).", body_style))

    story.append(Paragraph("REFERENCES", h1_style))
    refs = [
        "[1] Alkhalaf M., Yu P., Yin M. and Deng C. (2024), 'Applying generative AI with retrieval augmented generation to summarize and extract key clinical information from electronic health records', Journal of Biomedical Informatics, Vol. 156, Art. No. 104662.",
        "[2] Ayers J.W., Poliak A., Dredze M., Leas E.C., Zhu Z., Kelley J.B., Faix D.J., Goodman A.M., Longhurst C.A., Hogarth M. and Smith D.M. (2023), 'Comparing physician and artificial intelligence chatbot responses to patient questions posted to a public social media forum', JAMA Internal Medicine, Vol. 183, No. 6, pp. 589–596.",
        "[3] Chen Z., Hernández-Cano A., Angelopoulos F., et al. (2023), 'MEDITRON-70B: Scaling Medical Pretraining for Large Language Models', arXiv preprint arXiv:2311.16079.",
        "[4] Dagli M.M., Oettl F.C., Gujral J., Malhotra K., Ghenbot Y., Yoon J.W., Ozturk A.K. and Welch W.C. (2024), 'Clinical accuracy, relevance, clarity, and emotional sensitivity of large language models to surgical patient questions', JMIR Formative Research, Vol. 8, e56165.",
        "[5] Expo, 'Expo and React Native Open-Source Framework Documentation', Available at: https://docs.expo.dev/.",
        "[6] FastAPI, 'FastAPI Asynchronous Web Framework Documentation', Available at: https://fastapi.tiangolo.com/.",
        "[7] Health Level Seven International, 'HL7 FHIR: Fast Healthcare Interoperability Resources Release 4', Official Standard Specification.",
        "[8] Labrak Y., Bazoge A., Morin E., et al. (2024), 'BioMistral: A Collection of Open-Source Pretrained Large Language Models for Medical Domains', arXiv preprint arXiv:2402.13929.",
        "[9] Lewis P., Perez E., Piktus A., Petroni F., Karpukhin V., Goyal N., Küttler H., Lewis M., Yih W.T., Rocktäschel T., Riedel S. and Kiela D. (2020), 'Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks', Advances in Neural Information Processing Systems, Vol. 33, pp. 9459–9474.",
        "[10] Li Y., Wu S., Smith C., Lo T. and Liu B. (2024), 'Improving clinical note generation from complex doctor–patient conversation', arXiv preprint arXiv:2408.14568.",
        "[11] Low Y.S., Jackson M.L., Hyde R.J., Brown R.E., Sanghavi N.M., et al. (2024), 'Answering real-world clinical questions using large language model based systems', arXiv preprint arXiv:2407.00541.",
        "[12] Lu Y., Zhao X. and Wang J. (2024), 'ClinicalRAG: Enhancing clinical decision support through heterogeneous knowledge retrieval', Proceedings of the 1st Workshop on Towards Knowledgeable Language Models, pp. 64–68.",
        "[13] MITRE Corporation, 'Synthea: An Open-Source Synthetic Patient Population Simulator', Available at: https://synthetichealth.github.io/synthea/.",
        "[14] Nori H., King N., McKinney S.M., Carignan D. and Horvitz E. (2023), 'Capabilities of GPT-4 on Medical Challenge Problems', arXiv preprint arXiv:2303.13375.",
        "[15] Oliveira J.D., Santos H.D.P., Ulbrich A.H.D.P.S., Couto J.C., et al. (2025), 'Development and evaluation of a clinical note summarization system using large language models', Communications Medicine, Vol. 5, Art. No. 376.",
        "[16] PostgreSQL Global Development Group, 'PostgreSQL 18 Documentation and Standards', Available at: https://www.postgresql.org/docs/.",
        "[17] Qdrant, 'Qdrant Vector Database Engine Documentation', Available at: https://qdrant.tech/documentation/.",
        "[18] Sezgin E., Sirrianni J.W. and Kranz K. (2024), 'Evaluation of a digital scribe: Conversation summarization for emergency department consultation calls', Applied Clinical Informatics, Vol. 15, No. 3, pp. 600–611.",
        "[19] Singhal K., Azizi S., Tu T., Mahdavi S.S., Wei J., Chung H.W., Scales N., Tanwani A.K., Cole-Lewis H., Pfohl S., et al. (2023), 'Large language models encode clinical knowledge', Nature, Vol. 620, pp. 172–180.",
        "[20] Singhal K., Tu T., Gottweis J., Sayres R., Wulczyn E., Hou L., Clark J., Azizi S., Rajani N., Matschiner A., et al. (2024), 'Toward expert-level medical question answering with large language models', Nature Medicine, Vol. 30, pp. 247–255.",
        "[21] Small C.R., et al. (2024), 'Large Language Model–Based Responses to Patients’ In-Basket Messages: A Physician Evaluation Study', Journal of Medical Internet Research, Vol. 26, e56789.",
        "[22] Van Veen D., Van Uden C., Blankemeier L., Delbrouck J.B., Aali A., Bluethgen C., Pareek A., Polacin M., Collins W., Ahlawat S., et al. (2024), 'Adapted large language models can outperform medical experts in clinical text summarization', Nature Medicine, Vol. 30, pp. 1134–1142.",
        "[23] Xiong G., Jin Q., Lu Z. and Zhang A. (2024), 'Benchmarking Retrieval-Augmented Generation for Medicine', Findings of the Association for Computational Linguistics: ACL 2024, pp. 6233–6251.",
        "[24] Xiong G., Jin Q., Wang X., Zhang M., Lu Z. and Zhang A. (2024), 'Improving Retrieval-Augmented Generation in Medicine with Iterative Follow-up Questions', arXiv preprint arXiv:2408.00727.",
        "[25] Yang X., Chen A., PourNejatian N., Shin H.C., Smith K.E., Parisien C., Compas C., Martin C., Flores M.G., et al. (2022), 'A large language model for electronic health records (GatorTron)', npj Digital Medicine, Vol. 5, Art. No. 194.",
        "[26] Ye J., et al. (2024), 'Doctor versus artificial intelligence: Patient and physician evaluation of large language model responses to rheumatology patient questions', Arthritis & Rheumatology, Vol. 76, No. 3, pp. 479–484.",
        "[27] Zakka C., Shad R., Chaurasia A., Dalal A., Reddy S., Aly A., Huggins M.A., et al. (2023), 'Almanac: Retrieval-augmented language models for clinical medicine', arXiv preprint arXiv:2303.01229."
    ]
    for r in refs:
        story.append(Paragraph(r, ParagraphStyle('Ref', parent=body_style, fontSize=8, leading=10.5, spaceBefore=1, spaceAfter=2)))

    doc.build(story, canvasmaker=NumberedCanvas)
    print(f"Successfully generated PDF: {pdf_path} (Size: {os.path.getsize(pdf_path)} bytes)")

if __name__ == "__main__":
    generate_pdf()
