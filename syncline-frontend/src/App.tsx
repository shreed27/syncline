import { MotionConfig } from "motion/react";
import { useEffect } from "react";
import Header from "./components/Header";
import Footer from "./components/Footer";
import Hero from "./sections/Hero";
import Flow from "./sections/Flow";
import Compare from "./sections/Compare";
import Bento from "./sections/Bento";
import Pricing from "./sections/Pricing";
import Report from "./sections/Report";
import ContactDialog from "./components/ContactDialog";

/** Pause each section's looping animations while it's off screen. */
function usePauseOffscreen() {
  useEffect(() => {
    const io = new IntersectionObserver((entries) => entries.forEach((e) => e.target.classList.toggle("is-off", !e.isIntersecting)), { rootMargin: "200px 0px" });
    document.querySelectorAll("main > section, footer").forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, []);
}

/** Section links scroll without putting #section in the address; a shared link with one scrolls there, then drops it. */
function useCleanSectionLinks() {
  useEffect(() => {
    const go = (id: string, focus = false) => {
      const el = id === "top" ? null : document.getElementById(id);
      if (id !== "top" && !el) return false;
      if (el) el.scrollIntoView({ block: "start" });
      else window.scrollTo({ top: 0 });
      if (focus && el) {
        if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1");
        el.focus({ preventScroll: true });
      }
      return true;
    };
    const clean = () => {
      if (location.hash && location.hash !== "#talk") history.replaceState(history.state, "", location.pathname + location.search);
    };
    const onClick = (e: MouseEvent) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = (e.target as HTMLElement).closest?.("a[href^='#']") as HTMLAnchorElement | null;
      const id = a?.getAttribute("href")?.slice(1);
      if (!a || !id || id === "talk") return; // #talk opens the contact form
      if (go(id, id === "main")) e.preventDefault();
    };
    const id = location.hash.slice(1);
    if (id && id !== "talk") {
      requestAnimationFrame(() => go(decodeURIComponent(id)));
      clean();
    }
    window.addEventListener("hashchange", clean);
    document.addEventListener("click", onClick);
    return () => {
      window.removeEventListener("hashchange", clean);
      document.removeEventListener("click", onClick);
    };
  }, []);
}

export default function App() {
  usePauseOffscreen();
  useCleanSectionLinks();
  return (
    <MotionConfig reducedMotion="user">
      <a className="skip" href="#main">Skip to content</a>
      <Header />
      <main id="main">
        <Hero />
        <Flow />
        <Report />
        <Compare />
        <Bento />
        <Pricing />
      </main>
      <Footer />
      <ContactDialog />
    </MotionConfig>
  );
}
