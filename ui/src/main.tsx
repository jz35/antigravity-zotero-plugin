import { render } from "preact";
import { App } from "@modelcontextprotocol/ext-apps";
import { ZoteroReaderApp } from "./ReaderApp";

const mcpApp = new App({ name: "Zotero Paper Reader", version: "2.0.0" }, {});

render(<ZoteroReaderApp app={mcpApp} />, document.getElementById("app")!);
