import { access, cp } from "node:fs/promises";

await Promise.all([
  access(".next/standalone/.olea/library.sqlite"),
  cp("public", ".next/standalone/public", { recursive: true }),
  cp(".next/static", ".next/standalone/.next/static", { recursive: true }),
]);
