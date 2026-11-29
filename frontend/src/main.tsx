import React from "react";
import ReactDOM from "react-dom/client";
import { StoreProvider } from "./app/store";
import { App } from "./app/App";
import "./styles/globals.css";
import "./styles/sources.css";
import "./styles/ai.css";
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <StoreProvider>
      <App />
    </StoreProvider>
  </React.StrictMode>,
);

import "./styles/reader.css";
import "./styles/workspace.css";
import "./styles/optical-scanner.css";
import "./styles/refinements.css";
import "./styles/premium.css";
import "./styles/product.css";
