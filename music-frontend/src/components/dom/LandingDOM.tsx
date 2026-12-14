"use dom";

import "../../styles/fonts.css";
import "../../styles/theme.css";
import "../../styles/layout.css";
import { LandingPage } from "../../features/landing/screen/LandingPage";

export default function LandingDOM({
  dom: _dom,
}: {
  dom?: import("expo/dom").DOMProps;
}) {
  void _dom;
  return (
    <div style={{ width: "100%", height: "100%" }}>
      <LandingPage />
    </div>
  );
}
