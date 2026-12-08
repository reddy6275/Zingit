/**
 * Animation Engine for FINDINGIT ai:
 * Uses free GSAP core + ScrollTrigger + Lenis smooth scrolling + lightweight SVG/cursor effects.
 * Strictly respects prefers-reduced-motion and the user Reduce Motion toggle,
 * and never blocks forms or navigation if CDNs fail.
 */
(function () {
  function isMotionReduced() {
    return (
      document.documentElement.classList.contains("reduce-motion") ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
  }

  function initLenis() {
    if (isMotionReduced() || !window.Lenis) return;
    try {
      const lenis = new window.Lenis({
        duration: 1.05,
        easing: (t) => Math.min(1, 1.001 - Math.pow(2, -10 * t)),
        smoothWheel: true,
      });
      function raf(time) {
        if (!isMotionReduced()) {
          lenis.raf(time);
          requestAnimationFrame(raf);
        }
      }
      requestAnimationFrame(raf);
    } catch (_e) {}
  }

  function initCursorFollower() {
    if (isMotionReduced()) return;
    if (window.matchMedia("(pointer: coarse)").matches || window.innerWidth < 1024) return;
    const dot = document.getElementById("cursor-follower");
    if (!dot) return;
    let visible = false;
    window.addEventListener("mousemove", (e) => {
      if (isMotionReduced()) return;
      if (!visible) {
        dot.style.opacity = "0.85";
        visible = true;
      }
      dot.style.left = e.clientX + "px";
      dot.style.top = e.clientY + "px";
    });
  }

  function initMagneticButtons() {
    if (isMotionReduced() || window.matchMedia("(pointer: coarse)").matches) return;
    document.querySelectorAll("[data-magnetic]").forEach((el) => {
      el.addEventListener("mousemove", (e) => {
        if (isMotionReduced()) return;
        const rect = el.getBoundingClientRect();
        const dx = (e.clientX - rect.left - rect.width / 2) * 0.14;
        const dy = (e.clientY - rect.top - rect.height / 2) * 0.14;
        el.style.transform = `translate(${dx}px, ${dy}px)`;
      });
      el.addEventListener("mouseleave", () => {
        el.style.transform = "";
      });
    });
  }

  function initGSAPAnimations() {
    if (isMotionReduced() || !window.gsap) return;
    const gsap = window.gsap;
    if (window.ScrollTrigger) {
      gsap.registerPlugin(window.ScrollTrigger);
    }

    // Staggered card & hero entrances
    const heroEls = document.querySelectorAll("[data-anim='hero']");
    if (heroEls.length) {
      gsap.from(heroEls, {
        y: 22,
        opacity: 0,
        duration: 0.55,
        stagger: 0.08,
        ease: "power3.out",
        clearProps: "transform,opacity",
      });
    }

    const revealEls = document.querySelectorAll("[data-anim='reveal']");
    revealEls.forEach((el, idx) => {
      if (window.ScrollTrigger) {
        gsap.from(el, {
          y: 24,
          opacity: 0,
          duration: 0.5,
          delay: (idx % 4) * 0.06,
          ease: "power2.out",
          clearProps: "transform,opacity",
          scrollTrigger: {
            trigger: el,
            start: "top 90%",
            once: true,
          },
        });
      }
    });

    // Floating stickers on landing
    document.querySelectorAll("[data-float]").forEach((el, i) => {
      gsap.to(el, {
        y: i % 2 === 0 ? -8 : 8,
        rotation: i % 2 === 0 ? 2 : -2,
        duration: 2.6 + i * 0.3,
        repeat: -1,
        yoyo: true,
        ease: "sine.inOut",
      });
    });
  }

  function animateCounter(el, targetValue) {
    if (!el) return;
    const target = Number(targetValue) || 0;
    if (isMotionReduced() || !window.gsap) {
      el.textContent = String(target);
      return;
    }
    const obj = { val: 0 };
    window.gsap.to(obj, {
      val: target,
      duration: 0.85,
      ease: "power2.out",
      onUpdate: () => {
        el.textContent = String(Math.round(obj.val));
      },
    });
  }

  function triggerRecoveryCelebration() {
    if (isMotionReduced()) return;
    const stamp = document.getElementById("case-closed-stamp");
    if (stamp && window.gsap) {
      window.gsap.fromTo(
        stamp,
        { scale: 2.2, opacity: 0, rotation: -18 },
        { scale: 1, opacity: 1, rotation: -6, duration: 0.55, ease: "back.out(1.7)" }
      );
    }
    if (window.confetti) {
      window.confetti({
        particleCount: 95,
        spread: 75,
        origin: { y: 0.65 },
        colors: ["#FF5836", "#D6F840", "#B8A8F8", "#141414"],
      });
    }
  }

  window.FindingAnimations = {
    animateCounter,
    triggerRecoveryCelebration,
  };

  document.addEventListener("DOMContentLoaded", () => {
    initLenis();
    initCursorFollower();
    initMagneticButtons();
    initGSAPAnimations();
  });
})();
