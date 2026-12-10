import { useEffect, useRef } from "react";
import ContactForm from "./ContactForm";

// "Talk to us" opens this: any link to #talk shows the form in a dialog instead of a page section.
export default function ContactDialog() {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const open = () => {
      if (window.location.hash !== "#talk") return;
      history.replaceState(null, "", window.location.pathname + window.location.search);
      ref.current?.showModal();
    };
    const onClick = (e: MouseEvent) => {
      const a = (e.target as HTMLElement).closest?.("a[href='#talk']");
      if (!a) return;
      e.preventDefault();
      ref.current?.showModal();
    };
    open();
    window.addEventListener("hashchange", open);
    document.addEventListener("click", onClick);
    return () => {
      window.removeEventListener("hashchange", open);
      document.removeEventListener("click", onClick);
    };
  }, []);

  return (
    <dialog ref={ref} className="talk-dialog" aria-labelledby="talk-title" onClick={(e) => e.target === ref.current && ref.current?.close()}>
      <div className="talk-body">
        <button type="button" className="talk-x" aria-label="Close" onClick={() => ref.current?.close()}>×</button>
        <p className="report-card-t" id="talk-title">Questions, or a bigger team?</p>
        <p className="report-card-s">More than 15 repos, SSO, your own cloud, or anything else. Leave your email and we'll reply within one working day.</p>
        <ContactForm id="talk-form" />
      </div>
    </dialog>
  );
}
