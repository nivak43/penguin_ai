// ES module entry for bundlers: import { mountAssistant } from "@penguinai/ai-assistant/widget"
//
// widget.js is a UMD file. Bundlers convert it to a module when the package sits in node_modules,
// but not when it's linked from elsewhere (npm link, file: dependencies); then it runs as a plain
// script and puts itself on window.PenguinAssistant. This entry works in both cases.
import * as loaded from "./widget.js";

const fromModule = loaded && (loaded.default || loaded);
const widget =
  fromModule && typeof fromModule.mountAssistant === "function" ? fromModule : globalThis.PenguinAssistant;

export const mountAssistant = (options) => widget.mountAssistant(options);
export default widget;
