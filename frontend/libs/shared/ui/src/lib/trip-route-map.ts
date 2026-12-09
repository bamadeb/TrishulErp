import {
  ChangeDetectionStrategy,
  Component,
  computed,
  input,
  signal,
} from '@angular/core';
import { MatTooltip } from '@angular/material/tooltip';

/** A GPS fix of a trip's trail, as the API returns it. */
export interface TripTrailPoint {
  recordedAt: string;
  latitude: number;
  longitude: number;
  accuracyM?: number | null;
  isMockLocation: boolean;
}

const MAP_W = 600;
const MAP_H = 400;
const MAP_PAD = 36;
const TILE = 256;
const MAX_ZOOM = 18;

// Same cleaning as the distance on the server (backend trk/distance.py), so the line drawn is the
// trail the kilometres were counted from.
const MAX_ACCURACY_M = 30;
const MAX_SPEED_KMPH = 120;
const MIN_MOVE_M = 5;
/** Good fixes further apart than this leave a stretch whose real path is unknown. */
const GAP_M = 150;
/** A stretch this long without a fix is labelled on the map (the server's GPS gap uses the same 2 minutes). */
const GAP_LABEL_MINUTES = 2;

interface MapPoint {
  x: number;
  y: number;
}

interface MapTile {
  href: string;
  x: number;
  y: number;
}

interface RouteMap {
  width: number;
  height: number;
  /** OpenStreetMap street tiles under the trail. */
  tiles: MapTile[];
  /** Runs of the cleaned trail where the good fixes are close together. */
  paths: string[];
  /** Straight jumps over stretches without a good fix (drawn dashed). `label` is set after 2+ minutes of nothing. */
  gaps: { a: MapPoint; b: MapPoint; label: string | null; mid: MapPoint }[];
  /** Every fix as sent, weak ones included, for the "all points" view. */
  rawPath: string;
  start: MapPoint;
  end: MapPoint;
  mock: MapPoint[];
  /** Weak or impossible fixes left out of the line. */
  hidden: number;
}

/** Web Mercator pixel position at a zoom level (the projection of the map tiles). */
function worldPx(lat: number, lng: number, zoom: number): MapPoint {
  const size = TILE * 2 ** zoom;
  const s = Math.sin((Math.max(-85, Math.min(85, lat)) * Math.PI) / 180);
  return {
    x: ((lng + 180) / 360) * size,
    y: (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * size,
  };
}

function metresBetween(a: TripTrailPoint, b: TripTrailPoint): number {
  const rad = Math.PI / 180;
  const dLat = (b.latitude - a.latitude) * rad;
  const dLng = (b.longitude - a.longitude) * rad;
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(a.latitude * rad) *
      Math.cos(b.latitude * rad) *
      Math.sin(dLng / 2) ** 2;
  return 2 * 6371008.8 * Math.asin(Math.sqrt(h));
}

/**
 * The trail without weak fixes (worse than 30 m), fake GPS, jumps faster than 120 km/h and
 * standing-still jitter. Network fixes of 50-500 m otherwise zig-zag the line off the road.
 * Falls back to every point when fewer than two survive.
 */
export function cleanTrail(points: readonly TripTrailPoint[]): TripTrailPoint[] {
  const usable = points.filter(
    (p) =>
      !p.isMockLocation && (p.accuracyM == null || p.accuracyM <= MAX_ACCURACY_M),
  );
  if (usable.length < 2) return [...points];
  const kept: TripTrailPoint[] = [usable[0]];
  for (const p of usable.slice(1)) {
    const anchor = kept[kept.length - 1];
    const seconds =
      (Date.parse(p.recordedAt) - Date.parse(anchor.recordedAt)) / 1000;
    if (seconds <= 0) continue;
    const m = metresBetween(anchor, p);
    if (m < MIN_MOVE_M || m / 1000 / (seconds / 3600) > MAX_SPEED_KMPH) continue;
    kept.push(p);
  }
  // Keep the real end point so the line finishes where the trip did.
  const last = usable[usable.length - 1];
  if (kept[kept.length - 1] !== last && kept.length > 1) kept.push(last);
  return kept.length >= 2 ? kept : [...points];
}

/** A Google Maps directions link that follows the good fixes of the trail, not Google's own shortest road. */
export function googleMapsUrl(points: readonly TripTrailPoint[]): string {
  const pts = cleanTrail(points);
  if (!pts.length) return '#';
  const f = (p: { latitude: number; longitude: number }) =>
    `${p.latitude.toFixed(6)},${p.longitude.toFixed(6)}`;
  // A weak fix as a waypoint snaps to a nearby place and sends Google on a detour.
  const mid = [0.2, 0.4, 0.6, 0.8]
    .map((r) => pts[Math.floor((pts.length - 1) * r)])
    .filter((p, i, list) => i === 0 || p !== list[i - 1]);
  const waypoints = pts.length > 2 ? `&waypoints=${mid.map(f).join('|')}` : '';
  return (
    'https://www.google.com/maps/dir/?api=1&travelmode=driving' +
    `&origin=${f(pts[0])}&destination=${f(pts[pts.length - 1])}` +
    waypoints
  );
}

/**
 * The GPS trail of a trip drawn on OpenStreetMap streets: the zoom is the closest at which the cleaned
 * trail fits the 600x400 canvas, and the tiles are placed in the same Web Mercator pixels. Weak fixes are
 * left out of the line (click the chip to see them), stretches without GPS are dashed and labelled.
 */
@Component({
  selector: 'trishul-trip-route-map',
  imports: [MatTooltip],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (map(); as m) {
      <svg
        class="route-map"
        [attr.viewBox]="'0 0 ' + m.width + ' ' + m.height"
        role="img"
        [attr.aria-label]="label()"
      >
        @for (t of m.tiles; track t.href) {
          <image
            [attr.href]="t.href"
            [attr.x]="t.x"
            [attr.y]="t.y"
            width="256"
            height="256"
          />
        }
        @if (showAll()) {
          <polyline class="raw-line" [attr.points]="m.rawPath" />
        }
        @for (g of m.gaps; track $index) {
          <line
            class="gap-halo"
            [attr.x1]="g.a.x"
            [attr.y1]="g.a.y"
            [attr.x2]="g.b.x"
            [attr.y2]="g.b.y"
          />
          <line
            class="gap"
            [attr.x1]="g.a.x"
            [attr.y1]="g.a.y"
            [attr.x2]="g.b.x"
            [attr.y2]="g.b.y"
          />
        }
        @for (p of m.paths; track $index) {
          <polyline class="line-halo" [attr.points]="p" />
          <polyline class="line" [attr.points]="p" />
        }
        @for (g of m.gaps; track $index) {
          @if (g.label) {
            <text class="gap-label-halo" [attr.x]="g.mid.x" [attr.y]="g.mid.y">
              {{ g.label }}
            </text>
            <text class="gap-label" [attr.x]="g.mid.x" [attr.y]="g.mid.y">
              {{ g.label }}
            </text>
          }
        }
        @for (p of m.mock; track $index) {
          <circle class="mock" [attr.cx]="p.x" [attr.cy]="p.y" r="3" />
        }
        <circle class="start" [attr.cx]="m.start.x" [attr.cy]="m.start.y" r="7" />
        <circle class="end" [attr.cx]="m.end.x" [attr.cy]="m.end.y" r="7" />
      </svg>
      <p class="map-credit">
        Map ©
        <a
          href="https://www.openstreetmap.org/copyright"
          target="_blank"
          rel="noopener"
          >OpenStreetMap</a
        >
        contributors
      </p>
      <div class="map-legend">
        <span><i class="start"></i> Start</span>
        <span><i class="end"></i> {{ finished() ? 'End' : 'Latest' }}</span>
        @if (m.mock.length) {
          <span><i class="mock"></i> Fake GPS</span>
        }
        @if (m.gaps.length) {
          <span
            matTooltip="No good GPS fix on this stretch: a weak signal (indoors, just after starting), or the phone stopped recording (power saving, the app closed). The real path is unknown and the distance counts it as a straight line, so it comes out short."
            ><i class="gap"></i> No good GPS</span
          >
        }
        @if (m.hidden) {
          <button
            type="button"
            class="hidden-fixes"
            [class.on]="showAll()"
            (click)="showAll.set(!showAll())"
            matTooltip="Fixes worse than 30 m, fake GPS, jumps faster than 120 km/h and standing-still jitter are left out of the line, the same as for the GPS distance. Click to show every point as sent (dashed)."
          >
            @if (showAll()) {
              <i class="raw"></i> All points shown
            } @else {
              {{ m.hidden }} weak points hidden
            }
          </button>
        }
        <a [href]="mapsUrl()" target="_blank" rel="noopener">
          Open in Google Maps
        </a>
      </div>
    } @else {
      <p class="none">No GPS points were recorded for this trip.</p>
    }
  `,
  styles: `
    :host {
      display: block;
    }
    .none {
      margin: 0;
      font: var(--mat-sys-body-small);
      color: var(--mat-sys-on-surface-variant);
    }
    .route-map {
      display: block;
      width: 100%;
      height: auto;
      border-radius: 8px;
      background: var(--mat-sys-surface-container);
      border: 1px solid var(--mat-sys-outline-variant);
    }
    /* Fixed colours: the street tiles are always light, whatever the app theme. */
    .line-halo {
      fill: none;
      stroke: #fff;
      stroke-width: 7;
      stroke-opacity: 0.85;
      stroke-linejoin: round;
      stroke-linecap: round;
    }
    .line {
      fill: none;
      stroke: #1d4ed8;
      stroke-width: 4;
      stroke-linejoin: round;
      stroke-linecap: round;
    }
    .gap-halo {
      stroke: #fff;
      stroke-width: 6;
      stroke-opacity: 0.85;
      stroke-linecap: round;
    }
    .gap {
      stroke: #1d4ed8;
      stroke-width: 3;
      stroke-dasharray: 2 7;
      stroke-linecap: round;
    }
    .gap-label,
    .gap-label-halo {
      font: 600 13px / 1 system-ui, sans-serif;
      text-anchor: middle;
      dominant-baseline: middle;
    }
    .gap-label-halo {
      fill: #fff;
      stroke: #fff;
      stroke-width: 5;
      stroke-linejoin: round;
    }
    .gap-label {
      fill: #b91c1c;
    }
    .raw-line {
      fill: none;
      stroke: #dc2626;
      stroke-width: 1.5;
      stroke-dasharray: 4 3;
      stroke-opacity: 0.8;
    }
    .route-map .start {
      fill: #22c55e;
      stroke: #fff;
      stroke-width: 2.5;
    }
    .route-map .end {
      fill: #ef4444;
      stroke: #fff;
      stroke-width: 2.5;
    }
    .route-map .mock {
      fill: #f59e0b;
    }
    .map-legend {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.4rem 1rem;
      margin-top: 0.4rem;
      font: var(--mat-sys-body-small);
    }
    .map-legend i {
      display: inline-block;
      width: 0.6rem;
      height: 0.6rem;
      margin-right: 0.25rem;
      border-radius: 50%;
    }
    .map-legend i.start {
      background: #22c55e;
    }
    .map-legend i.end {
      background: #ef4444;
    }
    .map-legend i.mock {
      background: #f59e0b;
    }
    .map-legend i.gap {
      width: 1rem;
      height: 0;
      border-radius: 0;
      border-top: 3px dotted #1d4ed8;
      vertical-align: middle;
    }
    .map-legend i.raw {
      width: 1rem;
      height: 0;
      border-radius: 0;
      border-top: 2px dashed #dc2626;
      vertical-align: middle;
    }
    .hidden-fixes {
      padding: 0.1rem 0.5rem;
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: 999px;
      background: none;
      color: inherit;
      font: inherit;
      cursor: pointer;
    }
    .hidden-fixes.on {
      background: var(--mat-sys-surface-container-high);
    }
    .map-legend a {
      margin-left: auto;
    }
    .map-credit {
      margin: 0.15rem 0 0;
      font: var(--mat-sys-label-small);
      color: var(--mat-sys-on-surface-variant);
      text-align: right;
    }
  `,
})
export class TripRouteMap {
  /** The trail (the API thins long ones for drawing). */
  readonly points = input.required<readonly TripTrailPoint[]>();
  /** Whether the trip has ended: the last point is then "End", else "Latest". */
  readonly finished = input(true);
  /** Accessible description of the map. */
  readonly label = input('Route of the trip');

  /** Draw every fix as sent (dashed), not only the cleaned trail. */
  protected readonly showAll = signal(false);
  protected readonly mapsUrl = computed(() => googleMapsUrl(this.points()));

  protected readonly map = computed<RouteMap | null>(() => {
    const all = this.points();
    if (!all.length) return null;
    const points = cleanTrail(all);
    const lats = points.map((p) => p.latitude);
    const lngs = points.map((p) => p.longitude);
    const [minLat, maxLat] = [Math.min(...lats), Math.max(...lats)];
    const [minLng, maxLng] = [Math.min(...lngs), Math.max(...lngs)];

    let zoom = MAX_ZOOM;
    for (; zoom > 1; zoom--) {
      const a = worldPx(maxLat, minLng, zoom);
      const b = worldPx(minLat, maxLng, zoom);
      if (b.x - a.x <= MAP_W - 2 * MAP_PAD && b.y - a.y <= MAP_H - 2 * MAP_PAD)
        break;
    }
    const a = worldPx(maxLat, minLng, zoom);
    const b = worldPx(minLat, maxLng, zoom);
    const originX = (a.x + b.x) / 2 - MAP_W / 2;
    const originY = (a.y + b.y) / 2 - MAP_H / 2;

    const tiles: MapTile[] = [];
    const count = 2 ** zoom;
    for (
      let ty = Math.floor(originY / TILE);
      ty * TILE < originY + MAP_H;
      ty++
    ) {
      if (ty < 0 || ty >= count) continue;
      for (
        let tx = Math.floor(originX / TILE);
        tx * TILE < originX + MAP_W;
        tx++
      ) {
        const wrapped = ((tx % count) + count) % count;
        tiles.push({
          href: `https://tile.openstreetmap.org/${zoom}/${wrapped}/${ty}.png`,
          x: tx * TILE - originX,
          y: ty * TILE - originY,
        });
      }
    }

    const at = (p: { latitude: number; longitude: number }): MapPoint => {
      const w = worldPx(p.latitude, p.longitude, zoom);
      return { x: w.x - originX, y: w.y - originY };
    };
    const line = (list: readonly TripTrailPoint[]): string =>
      list
        .map(at)
        .map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`)
        .join(' ');
    const xy = points.map(at);
    const paths: string[] = [];
    const gaps: RouteMap['gaps'] = [];
    let run: TripTrailPoint[] = [points[0]];
    for (let i = 1; i < points.length; i++) {
      if (metresBetween(points[i - 1], points[i]) > GAP_M) {
        const minutes =
          (Date.parse(points[i].recordedAt) -
            Date.parse(points[i - 1].recordedAt)) /
          60000;
        gaps.push({
          a: xy[i - 1],
          b: xy[i],
          label:
            minutes >= GAP_LABEL_MINUTES
              ? `${Math.round(minutes)} min no GPS`
              : null,
          mid: { x: (xy[i - 1].x + xy[i].x) / 2, y: (xy[i - 1].y + xy[i].y) / 2 },
        });
        if (run.length > 1) paths.push(line(run));
        run = [points[i]];
      } else {
        run.push(points[i]);
      }
    }
    if (run.length > 1) paths.push(line(run));
    return {
      width: MAP_W,
      height: MAP_H,
      tiles,
      paths,
      gaps,
      rawPath: line(all),
      start: xy[0],
      end: xy[xy.length - 1],
      // Fake GPS points are marked wherever they were, even though the line leaves them out.
      mock: all.filter((p) => p.isMockLocation).map(at),
      hidden: all.length - points.length,
    };
  });
}
