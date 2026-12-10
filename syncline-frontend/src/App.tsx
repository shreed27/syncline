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

export default function App() {
  usePauseOffscreen();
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
