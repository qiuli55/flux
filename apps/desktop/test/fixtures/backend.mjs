import { createServer } from "node:http";
const port = Number(process.argv[2]);
const mode = process.argv[3];
if (mode === "crash") { console.error("fixture failed to migrate"); process.exit(7); }
const server = createServer((_req, res) => {
  res.setHeader("Content-Type", "application/json");
  res.end(JSON.stringify({ success: true, data: { status: "ok" } }));
});
server.listen(port, "127.0.0.1");
if (mode === "late-crash") setTimeout(() => process.exit(9), 1000);
process.stdin.once("data", () => server.close(() => process.exit(0)));
