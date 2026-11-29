import { StrictMode, lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles/base.css";
import "./styles/sections.css";

// Evidence/asset tooling only: ?render=mark (transparent PNG export) and ?render=compare (SVG vs ortho 3D).
const RenderPage = lazy(() => import("./three/RenderPage"));
const render = new URLSearchParams(location.search).get("render");

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {render ? (
      <Suspense fallback={null}>
        <RenderPage kind={render} />
      </Suspense>
    ) : (
      <App />
    )}
  </StrictMode>,
);
