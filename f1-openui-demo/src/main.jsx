import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Renderer } from "@openuidev/react-lang";
import { ThemeProvider, openuiLibrary } from "@openuidev/react-ui";
import "@openuidev/react-ui/components.css";
import spec from "./f1.oui?raw";

function App() {
  const [n, setN] = useState(0);
  const [run, setRun] = useState(0);
  useEffect(() => {
    setN(0);
    const id = setInterval(() => setN((v) => (v >= spec.length ? (clearInterval(id), v) : v + 12)), 25);
    return () => clearInterval(id);
  }, [run]);
  const done = n >= spec.length;
  return (
    <ThemeProvider mode="dark">
      <div style={{ maxWidth: 1000, margin: "0 auto", padding: 24, fontFamily: "system-ui" }}>
        <div style={{ display: "flex", gap: 12, alignItems: "center", marginBottom: 16, color: "#999" }}>
          <button onClick={() => setRun((r) => r + 1)}>↻ Replay stream</button>
          <span>{done ? "stream complete" : `streaming OpenUI Lang… ${Math.round((n / spec.length) * 100)}%`}</span>
        </div>
        <Renderer response={spec.slice(0, n)} library={openuiLibrary} isStreaming={!done} />
        <details style={{ marginTop: 24, color: "#999" }}><summary>OpenUI Lang source (what the model emits)</summary><pre style={{ whiteSpace: "pre-wrap", fontSize: 12 }}>{spec}</pre></details>
      </div>
    </ThemeProvider>
  );
}
document.body.style.cssText = "margin:0;background:#111;color:#eee";
createRoot(document.getElementById("root")).render(<App />);
