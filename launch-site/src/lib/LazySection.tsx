import { Suspense, useEffect, useRef, useState, type ComponentType, type LazyExoticComponent } from "react";
import { requestRefresh } from "./gsap";

type Props = {
  component: LazyExoticComponent<ComponentType>;
  id: string;
  /** Reserved height while the chunk loads, so nothing shifts. */
  minHeight: string;
  label: string;
};

/** Mounts a React.lazy section only when it gets within ~1.5 viewports of the screen. */
export function LazySection({ component: C, id, minHeight, label }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [show, setShow] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setShow(true);
          io.disconnect();
        }
      },
      { rootMargin: "150% 0px 150% 0px" },
    );
    io.observe(el);
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    if (show) requestRefresh();
  }, [show]);

  const fallback = <div className="lazy-ph" style={{ minHeight }} role="status" aria-busy="true" aria-label={`Loading ${label}`} />;

  return (
    <div ref={ref} id={id} className="lazy-wrap" data-section={id}>
      {show ? (
        <Suspense fallback={fallback}>
          <Mounted onMount={requestRefresh}>
            <C />
          </Mounted>
        </Suspense>
      ) : (
        fallback
      )}
    </div>
  );
}

function Mounted({ children, onMount }: { children: React.ReactNode; onMount: () => void }) {
  useEffect(() => {
    onMount();
  }, [onMount]);
  return <>{children}</>;
}
