# RC Beam Designer for ETABS (ACI 318-19, SI)

Production-oriented Windows desktop application (Python + PySide6) for importing selected RC beams from ETABS, running editable beam redesign checks, and generating detailed calculation notes in DOCX/PDF.

## Features

- **Import from ETABS:** beams selected in the running model, with story and label as in ETABS. Importing again updates forces and keeps your bars.
- **Load combinations:** choose which ones to design for. Ultimate combinations are suggested from their names and factors.
- **Model Check:** shown before the import. Combinations without results, loads left out, response spectrum against static base shear with the scale factor needed (limit 100% or 85% in *Design Settings*), beam inertia, frame type, and a seismic table for X and Y. ETABS is only read.
- **Three zones per beam:** left (I-end), middle and right, each with its own forces, bars and stirrup spacing.
- **Auto Design:** follows a rebar table by beam depth (diameters, layers, stirrup spacing, side bars) and keeps the lightest arrangement that passes. Continuous beams get the same diameters and the same top bars over a shared support.
- **Deflection:** calculated from the ETABS dead and live load cases (ACI 24.2): live against L/360, long-term against L/480 or L/240. Without these cases the beam depth is compared with Table 9.3.1.1.
- **Extra bars:** extra top bars (L/4 + h or L/3), extra bottom bars (stop L/8 from the supports) and closer stirrups (L/5) each have their own length and diameter, as on the office detail. The shares of the span are in Design Settings.
- **Compression steel:** counted only where the section needs it and the stirrups meet ACI 9.7.6.4 (at least Ø10).
- **Export CAD:** a DXF with the beam schedule in the office layout, sections, the standard details and one plan for each story. Office Arabic needs the fonts sosa.shx and xarb.shx in AutoCAD.
- **Stirrup legs:** set by beam width in *Design Settings*.
- **Beam Types:** a fixed table of beams. *Assign Types* gives each beam the lightest type of its size that passes, and the *Types* tab groups the beams. *Suggest From Beams* fills the table for you. *Save as My Default* keeps it for new projects. New projects start with the office table (*Office Table* loads it in an older project): B = dropped, HB = hidden, CB = cantilever. A type can be limited to a range of beam lengths; in the office table beams over 4 m start with Ø16 bottom bars.
- **Types after import:** every imported beam gets the lightest type that passes, except beams with bars set by hand. It can be turned off in *Design Settings*.
- **Choose Type:** click a cell in the *Type* column, or select beams of one size and click *Choose Type*, to pick the type by hand. The result of every type is shown first. The beam is then marked Manual, so automatic design asks before changing it.
- **Fail Reason:** what fails, where, and by how much. The beam details list every reason and a fix.
- **Quantities:** net steel by diameter in tonnes, concrete, and t/m³, for each beam, type and story.
- **Bars in each layer:** can be fixed by beam width in *Design Settings*, or for one beam.
- **Needed / Capacity:** a coloured table for each zone, and moment and shear diagrams with the capacity steps.
- **Other Options:** the best arrangements for a beam with their weight, to pick one by hand. For a beam that cannot pass, the program suggests a section size.
- **Edit Beam:** change anything by hand; the check updates at once.
- **Status:** PASS, REVIEW (detailing needs attention) or FAIL (not strong enough), in the table and on a plan of each story.
- **Projects:** save and open `.rcbeam` files.
- **Output:** Word calculation note with equations, numbers and ACI clauses (PDF if Word is installed), and an Excel workbook.
- **Short or detailed note:** the short note has the full calculation of the most stressed beam of each type, and of every beam that does not pass, with a table for the others. The detailed note calculates every beam. Both have the loads and combinations, the earthquake values, the ETABS combination behind each force, and a plan of each story coloured by needed / capacity.

Checks follow ACI 318-19: flexure with T sections and two bar layers, shear, torsion combined with shear, and bar and stirrup spacing.

## Folder Structure

```text
rc_beam_designer/
  app/
  design/
  integrations/
  models/
  reporting/
  ui/
  utils/
  main.py
tests/
requirements.txt
README.md
```

## Run on Windows

Double-click `Run RC Beam Designer.bat`. The first run installs what the program needs, and takes a few minutes. Python 3.11 or newer is required.

To try it without ETABS, open a command prompt in this folder and run `.venv\Scripts\python -m rc_beam_designer.main --offline`.

## Workflow

1. Run the analysis in ETABS and select the beams.
2. Click **Import Selected Beams** and tick the ultimate combinations. The beams get their types at once.
3. Look at the **Beams** table or the **Plan View**. Double-click a beam to edit it.
4. To change the allowed diameters, use **Design Settings**, then **Auto Design**.
5. Save the project (Ctrl+S), then create the report or the Excel summary.

## Report Output

- Main output: `RC_Beam_Calculation_Note.docx`
- Optional: `RC_Beam_Calculation_Note.pdf`
- Figures: `report_images/*.png`

## Windows EXE

- **Build on your PC:** run `build_exe_windows.bat`. The result is `dist\RCBeamDesigner\RCBeamDesigner.exe`.

Keep the whole `RCBeamDesigner` folder together; the EXE needs the files beside it.
To open the sample beams without ETABS, run `RCBeamDesigner.exe --offline`.
The log file is `%TEMP%\RCBeamDesigner.log`.

## Notes

- PDF conversion requires a Microsoft Word environment supported by `docx2pdf`.
- ETABS import switches the model to kN, m, C while reading and then restores its units.
- The suggested combinations are only a suggestion; check them before importing.
- Bars are not read from ETABS; they come from Auto Design or from you.
- Bars that change between zones extend past the zone limit by at least h or 12 bar diameters (9.7.3.3). Development and splice lengths are not checked.
- Frames that cannot be read (columns, other section shapes, non-concrete) are listed as skipped, never replaced by default data.
- Bars are in one or two layers. Not covered: seismic detailing (ACI 318-19 Chapter 18) and deep beams. The deflection of a cantilever does not include the rotation of its support.
- Tests: `pip install pytest`, then `python -m pytest tests`.
- Reference results: `python tests/reference.py save Project.rcbeam Folder` keeps the results of a project, and `python tests/reference.py compare Folder` lists the beams that a changed program gives other results, and why. Set `RC_BEAM_REFERENCE` to the folder to include it in the tests. The folder holds model data: keep it out of the repository.
- All calculations are in SI units (kN, m, mm, MPa).
