// Levanta el frontend si ya existe; si no, avisa y termina sin error para que el backend siga corriendo.
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";

if (!existsSync("frontend/package.json")) {
  console.log("frontend/ todavía no existe: por ahora solo corre el backend.");
  process.exit(0);
}

const front = spawn("npm", ["run", "dev"], { cwd: "frontend", stdio: "inherit", shell: true });
front.on("exit", (codigo) => process.exit(codigo ?? 0));
