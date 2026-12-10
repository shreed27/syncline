// ToolDock: an overlapping, tilted row of app-icon tiles that swells around the pointer,
// with one label that glides to whichever tile is nearest.
// Adapted from the techstack component for this site: same behaviour, but plain CSS classes
// (.td-*, in styles.css) instead of Tailwind, and `motion/react` (the current name of
// framer-motion, already installed) instead of the framer-motion package.

import {
  motion,
  useMotionValue,
  useReducedMotion,
  useSpring,
  useTransform,
  type MotionValue,
  type Variants,
} from "motion/react";
import * as React from "react";

const cn = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

export type ToolDockItem = {
  /** Shown in the tooltip and read out by screen readers. */
  label: string;
  /** Fills the tile. It is decorative: give images `alt=""`. */
  icon: React.ReactNode;
};

export type ToolDockProps = Omit<React.ComponentPropsWithoutRef<"div">, "children"> & {
  items: ToolDockItem[];
  /** Largest tile size in px. The row shrinks to fit a narrower container. */
  size?: number;
  /** How far each tile tucks under the one before it, as a share of its width. Negative leaves a gap instead. */
  overlap?: number;
  /** How much the tile under the pointer grows: 0.28 is 28%. */
  magnification?: number;
  /** Lean each tile its own way at rest. */
  tilt?: boolean;
  /** Accessible name for the list. */
  label?: string;
};

/** Fixed per position, so the row leans the same way on every render. */
const TILT = [-7, 5, -4, 8, -6, 4, -8, 6, -3, 7, -5, 6];
/** How many tile widths either side of the pointer still swell. */
const REACH = 1.2;
/** How far a fully swollen tile rises, in tile heights. */
const LIFT = 0.19;
/** Quick to settle, with no wobble. */
const SPRING = { stiffness: 520, damping: 40, mass: 0.5 };

/** Each slot's resting centre along the row, measured without transforms. */
type Layout = { centers: number[]; width: number };

/** How swollen tile `k` is with the pointer at `x`, from 0 to 1. */
function swellAt({ centers, width }: Layout, k: number, x: number) {
  const center = centers[k];
  if (!Number.isFinite(x) || center === undefined || !width) return 0;
  return Math.max(0, 1 - Math.abs(x - center) / width / REACH) ** 2;
}

/** The tiles deal themselves in, left to right, the first time the row is in view. */
const deal: Variants = {
  hidden: { opacity: 0, y: 12, scale: 0.94 },
  shown: ({ index, still }: { index: number; still: boolean }) => ({
    opacity: 1,
    y: 0,
    scale: 1,
    transition: still ? { duration: 0 } : { duration: 0.7, ease: [0.22, 1, 0.36, 1], delay: index * 0.04 },
    transitionEnd: { filter: "none" },
  }),
};

type DockTileProps = {
  item: ToolDockItem;
  index: number;
  count: number;
  pointer: MotionValue<number>;
  layout: React.RefObject<Layout>;
  still: boolean;
  overlap: number;
  magnification: number;
  tilt: boolean;
};

/**
 * One tile. Everything it does is worked out from the pointer's position along the row against
 * the tile's resting centre, never from what is under the pointer, so the hovered tile never flickers.
 * As a tile swells, the row opens up around it so no logo is covered more than at rest.
 */
const DockTile = React.memo(function DockTile({ item, index, count, pointer, layout, still, overlap, magnification, tilt }: DockTileProps) {
  const lean = tilt ? TILT[index % TILT.length] : 0;
  const room = Math.max(0, overlap + magnification / 2);

  const near = useTransform(pointer, (x) => (still ? 0 : swellAt(layout.current, index, x)));
  const push = useTransform(pointer, (x) => {
    if (still) return 0;
    const { centers, width } = layout.current;
    let shift = 0;
    for (let k = 0; k < centers.length; k++) {
      if (k !== index) shift += swellAt(layout.current, k, x) * (k < index ? 1 : -1);
    }
    return shift * width * room;
  });

  const swell = useSpring(near, SPRING);
  const x = useSpring(push, SPRING);
  const scale = useTransform(swell, (v) => 1 + v * magnification);
  const y = useTransform(swell, (v) => -v * LIFT * layout.current.width);
  const rotate = useTransform(swell, (v) => lean * (1 - v));

  return (
    <motion.li
      data-slot="tool-dock-item"
      custom={{ index, still }}
      variants={deal}
      className="td-slot"
      style={{ zIndex: count - index, marginLeft: index === 0 ? 0 : `calc(var(--tool-dock-size) * ${-overlap})` }}
    >
      <motion.div role="img" aria-label={item.label} style={{ x, y, scale, rotate }} className="td-icon">
        {item.icon}
      </motion.div>
    </motion.li>
  );
});

export function ToolDock({ items, size = 56, overlap = 0.12, magnification = 0.28, tilt = true, label = "Tools", className, ...props }: ToolDockProps) {
  const rail = React.useRef<HTMLUListElement>(null);
  const layout = React.useRef<Layout>({ centers: [], width: 0 });
  const still = useReducedMotion() ?? false;
  const pointer = useMotionValue(Number.POSITIVE_INFINITY);
  const [active, setActive] = React.useState<number | null>(null);
  const current = React.useRef<number | null>(null);
  const [glide, setGlide] = React.useState(false);
  const [at, setAt] = React.useState(0);
  const [text, setText] = React.useState(items[0]?.label ?? "");

  React.useEffect(() => {
    const el = rail.current;
    if (!el) return;
    const measure = () => {
      const slots = [...el.children] as HTMLElement[];
      layout.current = { centers: slots.map((li) => li.offsetLeft + li.offsetWidth / 2), width: slots[0]?.offsetWidth ?? 0 };
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [items.length]);

  const track = (clientX: number) => {
    const el = rail.current;
    if (!el) return;
    const x = clientX - el.getBoundingClientRect().left;
    pointer.set(x);
    const { centers } = layout.current;
    if (centers.length === 0) return;
    let nearest = 0;
    for (let i = 1; i < centers.length; i++) {
      if (Math.abs(x - centers[i]) < Math.abs(x - centers[nearest])) nearest = i;
    }
    if (nearest === current.current) return;
    setGlide(current.current !== null);
    current.current = nearest;
    setActive(nearest);
    setText(items[nearest].label);
    setAt(centers[nearest]);
  };

  const release = () => {
    pointer.set(Number.POSITIVE_INFINITY);
    current.current = null;
    setActive(null);
  };

  const span = 1 + (items.length - 1) * (1 - overlap) + 2 * Math.max(0, overlap + magnification / 2);
  const rise = LIFT + magnification;

  return (
    <div data-slot="tool-dock" className={cn("td", className)} {...props}>
      <div
        className="td-inner"
        style={{ "--tool-dock-size": `min(${size}px, calc((100cqw - 1rem) / ${span}))`, "--tool-dock-rise": rise } as React.CSSProperties}
      >
        <span
          aria-hidden
          data-slot="tool-dock-tooltip"
          data-state={active === null ? "closed" : "open"}
          className={cn("td-tip", glide ? "td-glide" : "td-fade")}
          style={{ translate: `calc(${at}px - 50%) 0` }}
        >
          {text}
          <span className="td-arrow" />
        </span>

        <motion.ul
          ref={rail}
          role="list"
          aria-label={label}
          initial="hidden"
          whileInView="shown"
          viewport={{ once: true, amount: 0.2 }}
          onPointerMove={(event) => track(event.clientX)}
          onPointerDown={(event) => track(event.clientX)}
          onPointerLeave={release}
          onPointerUp={(event) => { if (event.pointerType !== "mouse") release(); }}
          onPointerCancel={release}
          className="td-rail"
        >
          {items.map((item, index) => (
            <DockTile key={item.label} item={item} index={index} count={items.length} pointer={pointer} layout={layout} still={still} overlap={overlap} magnification={magnification} tilt={tilt} />
          ))}
        </motion.ul>
      </div>
    </div>
  );
}

/** An app-icon tile for a logo: a rounded square with a soft lift and a top highlight. Set its colour with `style` or `className`. */
export function ToolDockTile({ className, children, ...props }: React.ComponentPropsWithoutRef<"div">) {
  return (
    <div data-slot="tool-dock-tile" className={cn("td-tile", className)} {...props}>
      {children}
    </div>
  );
}
