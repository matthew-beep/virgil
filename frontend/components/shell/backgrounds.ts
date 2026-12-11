// The art you can put behind everything. Files are in public/background/.
export type Art = { id: string; name: string; video: string; poster: string; megabytes: number };

function art(id: string, name: string, megabytes: number): Art {
  return { id, name, megabytes, video: `/background/${id}.mp4`, poster: `/background/${id}-poster.jpg` };
}

export const BACKGROUNDS: Art[] = [
  art("jdm", "JDM", 27.9),
  art("pixel-city", "Pixel City", 3.6),
  art("forest", "Forest", 0.8),
  art("motel", "Motel", 1.4),
  art("catcoffee", "Coffee", 4.8),
  art("conbini", "Conbini", 15),
  art("away-from-home", "Away From Home", 9.4),
  art("cherry-blossom", "Cherry Blossoms", 3.5),
  art("torii-gate", "Torii Gate", 14.3),
  art("swiss-alps", "Alps", 4.5),
];

export const DEFAULT_BACKGROUND = "jdm";
