// Warm project dot palette — deliberately excludes Virgil blue (--virgil).
const PROJECT_DOTS = ["#d9a45b", "#6fa888", "#c4847a", "#b8946e", "#9f85a6", "#7a9e9f"];

// The same name always gets the same color.
export function projectColor(name: string | null): string | null {
  if (!name) return null;
  let hash = 0;
  for (let i = 0; i < name.length; i++) hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
  return PROJECT_DOTS[hash % PROJECT_DOTS.length];
}
