/** Basemap providers for the farm boundary map. These are real tile services, never generated imagery.
 *  A basemap is context for drawing only: it is NOT a Sentinel-2 observation of this farm.
 *  URLs/attributions can be overridden at build time (VITE_SATELLITE_TILE_URL, VITE_SATELLITE_ATTRIBUTION,
 *  VITE_TERRAIN_TILE_URL, VITE_STREET_TILE_URL) e.g. to use a licensed commercial provider in production. */
export type LayerId = "satellite" | "hybrid" | "terrain" | "street";
export interface TileDef { url: string; attribution: string; maxZoom: number; maxNativeZoom?: number; subdomains?: string }
export interface BaseLayer { id: LayerId; tiles: TileDef; labels?: TileDef }

const env = import.meta.env as Record<string, string | undefined>;
const ESRI_ATTR = env.VITE_SATELLITE_ATTRIBUTION ?? "Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community";
const OSM_ATTR = "© <a href=\"https://www.openstreetmap.org/copyright\">OpenStreetMap</a> contributors";

const imagery: TileDef = { url: env.VITE_SATELLITE_TILE_URL ?? "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", attribution: ESRI_ATTR, maxZoom: 20, maxNativeZoom: 19 };
const labels: TileDef = { url: "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}", attribution: "Labels © Esri", maxZoom: 20, maxNativeZoom: 19 };

export const BASE_LAYERS: BaseLayer[] = [
  { id: "satellite", tiles: imagery },
  { id: "hybrid", tiles: imagery, labels },
  { id: "terrain", tiles: { url: env.VITE_TERRAIN_TILE_URL ?? "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", subdomains: "abc", maxZoom: 17, attribution: `Map data ${OSM_ATTR}, <a href="https://viewfinderpanoramas.org">SRTM</a> | Style © <a href="https://opentopomap.org">OpenTopoMap</a> (<a href="https://creativecommons.org/licenses/by-sa/3.0/">CC-BY-SA</a>)` } },
  { id: "street", tiles: { url: env.VITE_STREET_TILE_URL ?? "https://tile.openstreetmap.org/{z}/{x}/{y}.png", maxZoom: 19, attribution: OSM_ATTR } },
];
export const layerById = (id: LayerId) => BASE_LAYERS.find((l) => l.id === id) ?? BASE_LAYERS[0];

/** Default extent when there is no boundary yet: all of India. Never applied while editing an existing farm. */
export const INDIA_CENTER: [number, number] = [22.5, 79.0];
export const INDIA_ZOOM = 5;
