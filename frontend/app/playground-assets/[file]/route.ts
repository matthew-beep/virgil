import { readFile } from "node:fs/promises";
import path from "node:path";
import { NextResponse } from "next/server";

const RUNTIME_DIR = path.join(process.cwd(), "public", "playground-runtime");
const SAFE_FILE = /^[A-Za-z0-9._-]+\.js$/;

// Serve the local Playground runtime bundles with explicit CORS headers so
// sandboxed `srcdoc` iframes (opaque `null` origin) can import them reliably
// in both `next dev` and `next start`.
export async function GET(
  _req: Request,
  context: { params: Promise<{ file: string }> },
) {
  const { file } = await context.params;
  if (!SAFE_FILE.test(file)) {
    return new NextResponse("Not found", { status: 404 });
  }
  try {
    const body = await readFile(path.join(RUNTIME_DIR, file));
    return new NextResponse(body, {
      status: 200,
      headers: {
        "Content-Type": "application/javascript; charset=utf-8",
        "Access-Control-Allow-Origin": "*",
        "Cache-Control": "public, max-age=3600",
      },
    });
  } catch {
    return new NextResponse("Not found", { status: 404 });
  }
}
