// Neo4j-browser-like colors, one per node label.
export const LABEL_COLORS = {
  Customer: "#F79767",
  Complaint: "#4C8EDA",
  Product: "#57C7E3",
  Reason: "#F16667",
  Procedure: "#C9B28F",
  RootCause: "#8DCC93",
  Investigation: "#ECB5C9",
  Evidence: "#FFC454",
  Resolution: "#C990C0",
};

export const labelColor = (label) => LABEL_COLORS[label] || "#A5ABB6";

// One color per community, assigned by size order (largest community first).
export const COMMUNITY_PALETTE = [
  "#3B82F6", "#F97316", "#10B981", "#EF4444", "#8B5CF6",
  "#EAB308", "#EC4899", "#14B8A6", "#84CC16", "#6366F1",
  "#F43F5E", "#0EA5E9", "#A855F7", "#22C55E", "#D97706",
];

export const communityColor = (index) =>
  COMMUNITY_PALETTE[index % COMMUNITY_PALETTE.length];

export const FADED = "#D5D8DD";

// The complaint being classified.
export const NEW_COLOR = "#111827";
