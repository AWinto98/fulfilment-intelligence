import { build } from "esbuild";
import { copyFile, readFile } from "node:fs/promises";

// The terminal is also embedded as a plain script in Streamlit.
// Supply its two formatting helpers at the module boundary.
await build({
  entryPoints: ["src/main.tsx"],
  bundle: true,
  minify: true,
  format: "esm",
  target: "es2022",
  outfile: "dist/workspace.js",
  plugins: [
    {
      name: "dispatch",
      setup(builder) {
        builder.onLoad(
          { filter: /\/app\/dispatch\.js$/ },
          async ({ path }) => ({
            contents:
              "export default function mount(context, promised, iconPair){" +
              (await readFile(path, "utf8")) +
              "\nreturn dispatch(context)}",
          }),
        );
      },
    },
  ],
});
await copyFile("index.html", "dist/index.html");
