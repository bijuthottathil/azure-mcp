"""Makes the sample PDFs in documents/, with manifest.json, which says what each one is about.

    uv run --group documents python -m scripts.make_documents

They are invented, like the machines and staff, and fit them: the same limits, certifications and work orders.
"""

import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from scripts.seed_data import COMPRESSOR, TURBINE

FOLDER = Path(__file__).parents[1] / "documents"
CP, GT, ALL = ["compressor"], ["gas turbine"], ["compressor", "gas turbine"]
BLUE = colors.HexColor("#1f3a5f")
COMPRESSOR_REPAIR = "Everyone who does this work needs a valid Rotating Equipment Maintenance and a valid Lockout Tagout certification. If either has expired, the person may not take part, not even to help."
TURBINE_REPAIR = "Everyone who does this work needs a valid Gas Turbine Maintenance and a valid Lockout Tagout certification. If either has expired, the person may not take part, not even to help."


def limits(sensors: dict) -> list[list[str]]:
    rows = [["Reading", "Unit", "Normal", "Alarm", "Trip"]]
    return rows + [
        [name.replace("_", " ").replace("temp", "temperature"), unit, *(f"{v:g}" for v in values)]
        for name, (unit, *values) in sensors.items()
    ]


# Each section is a heading and its content: a text, a list of steps, a warning, or a table.
def document(id, title, kind, applies_to, version, status, *sections, asset_id="", folder=None):
    return {
        "document_id": id, "title": title, "type": kind, "applies_to": applies_to, "version": version, "status": status,
        "asset_id": asset_id, "file": f"{folder or kind + 's'}/{id}_v{version}.pdf", "sections": sections,
    }  # fmt: skip


def warn(text: str) -> tuple[str, str]:
    return ("warning", text)


DOCUMENTS = [
    document(
        "MAN-CP-001", "Compressor operating manual", "manual", CP, "4", "approved",
        ("Purpose", "This manual describes how the centrifugal compressors CP-101 to CP-601 are run and watched. Each one is driven by the gas turbine of the same train and moves gas into the pipeline."),
        ("Operating limits", "At an alarm the compressor may go on running, but somebody must act. At a trip the control system stops it by itself.", limits(COMPRESSOR)),
        ("What to do at an alarm", "One reading past its alarm: inform the shift lead and follow the procedure for that reading. Vibration and bearing temperature past their alarm together point to a damaged drive-end bearing: plan a controlled stop within 24 hours and follow SOP-CP-002.", warn("Never raise an alarm limit or switch off a trip to keep the compressor running.")),
        ("Controlled stop", ["Tell the control room and the gas dispatcher.", "Lower the speed to 60 percent over 15 minutes.", "Open the recycle valve fully before the flow falls below the surge line.", "Stop the driver and let the lubricating oil pump run for 30 more minutes.", "Close the suction and discharge valves and vent the casing."]),
        ("Regular maintenance", "Change the lubricating oil and its filter every 4,000 running hours. Inspect the drive-end bearing every 8,000 running hours. Inspect the dry gas seal every 16,000 running hours, and replace it after 32,000 at the latest."),
    ),
    document(
        "MAN-GT-001", "Gas turbine operating manual", "manual", GT, "3", "approved",
        ("Purpose", "This manual describes how the gas turbines GT-101 to GT-601 are run and watched."),
        ("Operating limits", "At an alarm the turbine may go on running, but somebody must act. At a trip the control system stops it by itself.", limits(TURBINE)),
        ("What to do at an alarm", "Exhaust temperature past its alarm: lower the load by 10 percent at once and follow SOP-GT-003. Vibration past its alarm: hold the load, don't speed up, and call a vibration analyst.", warn("Don't restart a turbine after an exhaust temperature trip until the fuel nozzles and thermocouples have been inspected.")),
        ("Starting after a repair", ["Check that all lockout tags have been removed and signed off.", "Turn the rotor with the turning gear for at least 4 hours.", "Purge the exhaust duct for 5 minutes before ignition.", "Hold at idle for 10 minutes and compare all exhaust temperatures. They may differ by at most 25 C.", "Raise the load by at most 10 percent every 5 minutes."]),
        ("Regular maintenance", "Borescope inspection every 8,000 running hours. Replace the fuel nozzles every 16,000 running hours. Replace the inlet air filters when their pressure drop passes 6 mbar."),
    ),
    document(
        "SOP-CP-002", "Compressor: high vibration and bearing temperature", "procedure", CP, "2", "approved",
        ("When to use this", "When a compressor's vibration or bearing temperature is past its alarm limit, or either climbs steadily for more than three days."),
        ("First checks", ["Compare the reading with the other sensors. One sensor alone may be faulty. Both rising together are real.", "Look at the last seven days. A curve that gets steeper means that the bearing is getting worse quickly.", "Check the pressure and temperature of the lubricating oil, and the pressure drop over the oil filter.", "Listen at the drive end and look for oil leaks."]),
        ("Decide", "Vibration only: check the alignment and the coupling within three days. Bearing temperature only: change the oil and its filter, and look again after 24 hours. Both past their alarm: make a controlled stop within 24 hours, then inspect the drive-end bearing and replace it by SOP-CP-004.", warn("Stop at once if vibration passes 10 mm/s or bearing temperature passes 115 C, before the trip does it.")),
        ("Who may do this", COMPRESSOR_REPAIR),
        ("Afterwards", "Record the readings before and after in the work order. Watch vibration every hour for the first 48 hours."),
    ),
    document(
        "SOP-CP-004", "Replacing a compressor's drive-end bearing", "procedure", CP, "3", "approved",
        ("Purpose", "Replacing the drive-end bearing of a compressor. Plan 30 labor hours: two people for two days. This version replaces version 2, whose tightening torque was too low."),
        ("Who may do this", COMPRESSOR_REPAIR),
        ("Parts and tools", "Drive-end bearing set, two casing gaskets, lubricating oil and filter, hydraulic puller, induction heater, dial gauge, and a torque wrench up to 400 Nm."),
        ("Make it safe", ["Make a controlled stop as in MAN-CP-001.", "Lock out and tag the driver, the lubricating oil pump and both gas valves, as in SAF-001.", "Vent the casing and test that no gas is left.", "Wait until the bearing housing is below 40 C."], warn("Test for gas again before you open the casing, and every 30 minutes while it is open.")),
        ("Replace the bearing", ["Remove the coupling guard and the coupling. Mark the position of both halves.", "Drain the oil and take off the bearing cap.", "Pull the old bearing with the hydraulic puller. Never hammer on the shaft.", "Inspect the shaft. If scratches are deeper than 0.05 mm, stop and call the rotating equipment engineer.", "Heat the new bearing to 110 C with the induction heater, never with a flame, and slide it on.", "Fit new gaskets and the bearing cap. Tighten the bolts crosswise to 280 Nm in three rounds.", "Align the coupling to within 0.05 mm and refit its guard."]),
        ("Test and hand over", ["Fill in new oil and run the oil pump for 30 minutes.", "Remove the locks and tags, each by the person who placed it.", "Run at 60 percent speed for one hour. Vibration must stay below 3 mm/s and bearing temperature below 85 C.", "Go to full speed and watch both for four hours.", "Close the work order with the readings."]),
    ),
    document(
        "SOP-CP-004", "Replacing a compressor's drive-end bearing", "procedure", CP, "2", "superseded",
        ("Replaced", "This version is no longer valid. Use version 3."),
        ("Replace the bearing", ["Pull the old bearing.", "Fit the new bearing. Tighten the bolts to 210 Nm in one round."]),
    ),
    document(
        "SOP-CP-006", "Replacing a compressor's dry gas seal", "procedure", CP, "2", "approved",
        ("Purpose", "Replacing the dry gas seal cartridge when seal gas leakage has doubled, or after 32,000 running hours. Plan 24 labor hours."),
        ("Who may do this", COMPRESSOR_REPAIR),
        ("Make it safe", ["Make a controlled stop as in MAN-CP-001.", "Lock out and tag as in SAF-001.", "Vent the casing and purge it with nitrogen until gas is below 10 percent of the lower explosive limit."]),
        ("Replace the seal", ["Take out the seal gas lines and cap them at once. The smallest dirt destroys a new seal.", "Pull the old cartridge with its assembly plate.", "Clean the bore and check it for scratches.", "Slide in the new cartridge without turning it. Seals for the two shaft ends aren't the same: check the arrow.", "Connect the seal gas and check for leaks at 5 bar with nitrogen."], warn("Never turn the shaft backwards after the new seal is in.")),
        ("Test", "Pressurize slowly, at most 5 bar a minute. Leakage must be below 3 cubic meters an hour at normal pressure."),
    ),
    document(
        "SOP-CP-009", "Balancing a compressor's rotor on site", "procedure", CP, "1", "draft",
        ("Draft", "This procedure has not been approved. Don't use it."),
        ("Balance the rotor", ["Attach a trial weight of 40 grams.", "Measure the vibration and work out the correction."]),
    ),
    document(
        "SOP-GT-003", "Gas turbine: high exhaust temperature", "procedure", GT, "2", "approved",
        ("When to use this", "When a gas turbine's exhaust temperature is past its alarm limit of 580 C. It trips at 610 C."),
        ("First checks", ["Lower the load by 10 percent at once. The temperature should fall within 10 minutes.", "Compare the single exhaust thermocouples. If one differs from the rest by more than 25 C, that thermocouple or the fuel nozzle in front of it is the likely cause.", "Check the pressure drop over the inlet air filters. Above 6 mbar, replace the filters.", "Check when the compressor section was last washed."]),
        ("Decide", "One thermocouple differs: replace it, then look again. Several next to each other differ: stop the turbine within 72 hours and clean or replace the fuel nozzles by SOP-GT-005. All are equally high: wash the compressor section by SOP-GT-007.", warn("If the temperature passes 600 C, or goes on rising after the load was lowered, stop the turbine at once.")),
        ("Who may do this", "Lowering the load is a task for the control room. " + TURBINE_REPAIR),
    ),
    document(
        "SOP-GT-005", "Cleaning and replacing a gas turbine's fuel nozzles", "procedure", GT, "3", "approved",
        ("Purpose", "Cleaning fuel nozzles with deposits, and replacing cracked ones. Plan 10 labor hours to clean a set and 16 to replace it."),
        ("Who may do this", TURBINE_REPAIR),
        ("Make it safe", ["Stop the turbine and let it cool on the turning gear for 24 hours.", "Close and lock out both fuel valves, as in SAF-001.", "Purge the fuel line with nitrogen."]),
        ("Clean or replace", ["Number each nozzle before you take it out. They must go back to the same place.", "Clean them in an ultrasonic bath for 30 minutes. Never use a wire brush.", "Look for cracks with dye penetrant. A cracked nozzle is always replaced, never welded.", "Test the flow of each nozzle. They may differ by at most 3 percent within a set.", "Fit them with new gaskets and tighten to 45 Nm."], warn("One cracked nozzle can melt the turbine blades behind it. Don't run on with it, not even at low load.")),
        ("Test", "Start as in MAN-GT-001. At idle, exhaust temperatures may differ by at most 25 C."),
    ),
    document(
        "SOP-GT-007", "Washing a gas turbine's compressor section offline", "procedure", GT, "1", "approved",
        ("Purpose", "Washing off deposits that make the turbine hot and weak. Plan 6 labor hours. Do it every 2,000 running hours, or when power has fallen by 3 percent."),
        ("Who may do this", TURBINE_REPAIR),
        ("Steps", ["Stop the turbine and let it cool until the casing is below 60 C.", "Lock out the fuel valves and the ignition, as in SAF-001.", "Turn the rotor with the starter and spray in 80 liters of warm water with cleaning fluid.", "Let it soak for 20 minutes, then rinse with clean water until it runs clear.", "Run the starter for 15 minutes to dry it.", "Remove the locks and start as in MAN-GT-001."], warn("Water on a casing above 60 C can bend it.")),
    ),
    document(
        "SAF-001", "Lockout and tagout", "safety", ALL, "5", "approved",
        ("Purpose", "Keeps machines from starting, and gas and pressure from being released, while people work on them. It applies to every repair on every machine at every site."),
        ("Who may do this", "Only people with a valid Lockout Tagout certification may place or remove a lock. An expired certification counts as none."),
        ("Lock out", ["Tell everyone affected and the control room.", "Stop the machine the normal way.", "Close off every energy source: electricity, fuel, gas, oil pressure and springs.", "Place your own lock and tag on each one. The tag has your name, the date and the work order's number.", "Release what is left: vent gas, drain oil and discharge capacitors.", "Try to start the machine. It must not move."], warn("One person, one lock, one key. Never remove another person's lock.")),
        ("Remove the lock", "Check that all people and tools are clear. Each person removes their own lock. If somebody has left the site, only the safety manager may have their lock removed, after calling them."),
        folder="safety",
    ),
    document(
        "SAF-002", "Gas release and hydrogen sulfide", "safety", ALL, "2", "approved",
        ("Purpose", "What to do when gas escapes, or when a detector shows hydrogen sulfide, H2S."),
        ("Alarm levels", "At 10 parts per million of H2S, leave the area. At 20 percent of the lower explosive limit of natural gas, stop all work and all sources of sparks."),
        ("What to do", ["Hold your breath, and leave across the wind and uphill.", "Sound the alarm and call the control room from a safe place.", "Go to the assembly point. The safety advisor counts everyone.", "Nobody goes back without breathing apparatus and a second person."], warn("You can't rely on smell: H2S stops your nose from working.")),
        folder="safety",
    ),
    document(
        "GDE-001", "Reading health scores and setting priorities", "guide", ALL, "2", "approved",
        ("What the score means", "The health score goes from 0 to 100. It compares a machine's readings with how it ran when it was in good order. It is an estimate, so always look at the readings too."),
        ("What to do", "", [["Health score", "Meaning", "What to do"], ["85 to 100", "Good", "Nothing"], ["70 to 84", "Early warning", "Plan an inspection within 14 days"], ["50 to 69", "Getting worse", "Repair within 7 days"], ["below 50", "Bad", "Controlled stop and repair within 24 hours"]]),
        ("Remaining life", "The days of remaining life assume that the machine goes on running as now. Under 30 days, order the parts at once. With more than one machine in alarm, start with the lowest score."),
    ),
    document(
        "REP-WO-5201", "Repair report: CP-201 drive-end bearing", "report", CP, "1", "approved",
        ("What happened", "Work order WO-5201. The vibration of CP-201 rose for nine days, and the bearing temperature followed two days later. The compressor was stopped before it tripped."),
        ("What we found", "The drive-end bearing was worn on one side. The cause was a coupling out of line by 0.18 mm, probably since the dry gas seal was replaced under WO-3201. The oil held metal particles."),
        ("What we did", "Priya Venkatesan replaced the bearing by SOP-CP-004 and aligned the coupling to 0.03 mm. It took 30 labor hours. Afterwards vibration was 2.1 mm/s and bearing temperature 71 C."),
        ("What we learned", "Check the alignment after every seal replacement. If vibration and bearing temperature rise together again on CP-201, check the coupling's alignment first: a new bearing alone won't last. Look at the foundation bolts too, because two were loose."),
        asset_id="CP-201",
    ),
    document(
        "REP-WO-4401", "Repair report: GT-401 fuel nozzles", "report", GT, "1", "approved",
        ("What happened", "Work order WO-4401. The exhaust temperature of GT-401 was uneven: three thermocouples next to each other read 40 C more than the rest."),
        ("What we found", "Three fuel nozzles had thick carbon deposits. The fuel gas filter before them was damaged and let dirt through."),
        ("What we did", "Magnus Thorvald cleaned all the nozzles by SOP-GT-005 and replaced the fuel gas filter. It took 10 labor hours. Afterwards all exhaust temperatures were within 12 C."),
        ("What we learned", "If exhaust temperature rises again on GT-401, check the fuel gas filter first. Two of the nozzles were near the end of their life and should be replaced, not cleaned, next time."),
        asset_id="GT-401",
    ),
]  # fmt: skip


def build(doc: dict, path: Path) -> None:
    base = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=base["BodyText"], fontSize=10.5, leading=15, spaceAfter=6)
    head = ParagraphStyle("head", parent=base["Heading2"], fontSize=13, textColor=BLUE, spaceBefore=12)
    alert = ParagraphStyle("alert", parent=body, spaceAfter=0, textColor=colors.HexColor("#7a1f1f"))

    def table(rows, widths=None, first=BLUE):
        cells = [[Paragraph(str(cell), body) for cell in row] for row in rows[1:]]
        top = [Paragraph(f"<font color='white'><b>{cell}</b></font>", body) for cell in rows[0]]
        made = Table([top, *cells], colWidths=widths, hAlign="LEFT")
        made.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), first), ("GRID", (0, 0), (-1, -1), 0.5, colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))  # fmt: skip
        return made

    story = [
        Paragraph(doc["title"], ParagraphStyle("title", parent=base["Title"], alignment=0, textColor=BLUE, fontSize=20)),
        table([["Document", "Version", "Status", "Applies to"], [doc["document_id"], doc["version"], doc["status"], ", ".join(doc["applies_to"])]], [45 * mm, 25 * mm, 35 * mm, 65 * mm]),
        Spacer(1, 4 * mm),
    ]  # fmt: skip
    for number, (heading, *parts) in enumerate(doc["sections"], 1):
        made = [Paragraph(f"Section {number}: {heading}", head)]
        for part in parts:
            if isinstance(part, tuple):
                box = Table([[Paragraph(f"<b>Warning:</b> {part[1]}", alert)]], colWidths=[170 * mm])
                box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fdecea")), ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#c0392b"))]))  # fmt: skip
                made += [Spacer(1, 2 * mm), box, Spacer(1, 2 * mm)]
            elif isinstance(part, str):
                made += [Paragraph(part, body)] if part else []
            elif isinstance(part[0], list):
                made.append(table(part))
            else:
                made += [Paragraph(f"Step {n}. {step}", body) for n, step in enumerate(part, 1)]
        story.append(KeepTogether(made))

    def footer(canvas, page):
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.grey)
        text = f"{doc['document_id']} v{doc['version']} | page {page.page} | Invented sample. Not for real equipment."
        canvas.drawString(20 * mm, 12 * mm, text)

    pdf = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm, bottomMargin=22 * mm, title=doc["title"], author="Digital twin demo", invariant=1)  # fmt: skip
    pdf.build(story, onFirstPage=footer, onLaterPages=footer)


def main() -> None:
    manifest = {}
    for doc in DOCUMENTS:
        path = FOLDER / doc["file"]
        path.parent.mkdir(parents=True, exist_ok=True)
        build(doc, path)
        manifest[doc["file"]] = {key: value for key, value in doc.items() if key not in ("file", "sections")}
    (FOLDER / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(f"Made {len(manifest)} PDFs in {FOLDER}.")


if __name__ == "__main__":
    main()
