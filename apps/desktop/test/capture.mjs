import { writeFile } from "node:fs/promises";

/** Capture the actual compositor surface even when Windows occludes the test window. */
export async function captureDesktop(app, path) {
  let timer;
  try {
    const png = await Promise.race([
      app.evaluate(async ({ BrowserWindow }) => {
        const window = BrowserWindow.getAllWindows()[0];
        if (!window) throw new Error("No desktop window to capture");
        const image = await window.webContents.capturePage(undefined, {
          stayHidden: true,
          stayAwake: true,
        });
        if (image.isEmpty())
          throw new Error("Desktop capture returned an empty image");
        return image.toPNG().toString("base64");
      }),
      new Promise((_, reject) => {
        timer = setTimeout(
          () => reject(new Error("Desktop capture timed out")),
          20_000,
        );
      }),
    ]);
    await writeFile(path, Buffer.from(png, "base64"));
  } finally {
    clearTimeout(timer);
  }
}
