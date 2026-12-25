// Import only an empty sheet. No components, wires, PCB or source engineering file.
const { folder, name, uuid } = __CLI__.args;
if (await eda.dmt_Project.getCurrentProjectInfo()) throw Error("NOT_EMPTY");
const data =
  '(kicad_sch (version 20231120) (generator "eeschema") (uuid "' +
  uuid +
  '") (paper "A4") (lib_symbols) (sheet_instances (path "/" (page "1"))))\r\n';
const file = new File([data], name + ".kicad_sch", {
  type: "application/octet-stream",
});
const result = await eda.sys_FileManager.importProjectByProjectFile(
  file,
  "KiCad",
  {
    importOption: "ImportDocument",
    associateFootprint: false,
    associate3DModel: false,
  },
  {
    operation: "Offline Client Local Path",
    folderPath: folder,
    fileFormat: "eprj3",
  },
);
return { imported: !!result };
