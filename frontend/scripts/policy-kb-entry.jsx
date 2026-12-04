// Renders the policy pages and the employee Help guide to HTML so scripts/build-policy-kb.mjs can
// turn them into the text the Ask HR assistant answers from. Never shipped in the web bundle.
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { POLICY_TABS } from "../src/pages/PolicyDocument.jsx";
import { getChatSections } from "../src/pages/Help.jsx";

const wrap = (node) => renderToStaticMarkup(<MemoryRouter>{node}</MemoryRouter>);
export function render() {
  const docs = POLICY_TABS.map((t) => {
    const C = t.render;
    return { doc: t.label, html: wrap(<C showRetailSections showCorporateSections employeeLocation={null} />) };
  });
  const help = getChatSections().map((s) => ({ doc: "HRMS Help guide", title: s.title, html: wrap(s.body) }));
  return { docs, help };
}
