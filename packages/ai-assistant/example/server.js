// A pretend customer website for trying @penguinai/ai-assistant locally.
//
// Put your key in example/.env (git-ignored):
//   PENGUIN_AI_API_KEY=bsk_...   (npm run keys:create "Local Demo")
//   PENGUIN_AI_URL=http://127.0.0.1:8100
//
// It serves one page with the widget and mounts the package's route at /api/assistant, exactly
// as a customer would (minus a login check, which a real site must add).
const http = require("http");
const fs = require("fs");
const path = require("path");

// Loads example/.env (KEY=value lines) without overriding variables already set
try {
  for (const line of fs.readFileSync(path.join(__dirname, ".env"), "utf8").split(/\r?\n/)) {
    const match = line.match(/^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/);
    if (match && !line.trim().startsWith("#") && match[2] && process.env[match[1]] === undefined) {
      process.env[match[1]] = match[2].replace(/^(["'])(.*)\1$/, "$2");
    }
  }
} catch {
  // no example/.env: use the environment
}

if (!process.env.PENGUIN_AI_API_KEY) {
  console.error("Set PENGUIN_AI_API_KEY in example/.env (create one with: npm run keys:create \"Local Demo\" from the repo root)");
  process.exit(1);
}

const { createAssistantHandler } = require("../src/index");

const port = Number(process.env.PORT || 5055);

const assistant = createAssistantHandler({
  routes: [
    { path: "/orders", description: "The customer's orders and their status" },
    { path: "/fleet", description: "The customer's mowers and vehicles" },
    { path: "/support", description: "Contact support" },
  ],
  vehicles: [
    { id: "DEMO-MOWER-1", name: "Mower One" },
    { id: "DEMO-PATROL-1", name: "Patrol Bot" },
  ],
});

const files = {
  "/": ["index.html", "text/html; charset=utf-8"],
  "/widget.js": ["../src/widget.js", "text/javascript; charset=utf-8"],
};

http
  .createServer((req, res) => {
    const url = req.url.split("?")[0];
    if (url === "/api/assistant") return assistant(req, res);
    // Pages the assistant may open all show the same demo page
    const file = files[url] || (["/orders", "/fleet", "/support"].includes(url) && files["/"]);
    if (!file) {
      res.writeHead(404);
      return res.end("Not found");
    }
    res.writeHead(200, { "Content-Type": file[1], "Cache-Control": "no-store" });
    fs.createReadStream(path.join(__dirname, file[0])).pipe(res);
  })
  .on("error", (err) => {
    if (err.code === "EADDRINUSE") {
      console.error(`Port ${port} is already in use: the demo is probably running already (open http://localhost:${port}),`);
      console.error(`or stop the other program, or use another port: PORT=5056 npm run example`);
      process.exit(1);
    }
    throw err;
  })
  .listen(port, () => console.log(`Demo site: http://localhost:${port}  (assistant at /api/assistant)`));
