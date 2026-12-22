import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
// bundled, so the local viewer makes no outside requests
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "@fontsource-variable/space-grotesk";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
