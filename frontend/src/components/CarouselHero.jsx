import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import {
  animate, motion, useAnimationFrame, useMotionValue, useMotionValueEvent, useReducedMotion,
} from 'framer-motion'
import Poster from './Poster'

/**
 * A 3D carousel hero: real movie posters arranged on a cylinder that rotates
 * through the viewer, with the active film named underneath.
 *
 * Built from CSS 3D transforms rather than a WebGL library. The whole effect is
 * `perspective` on the stage, `transform-style: preserve-3d` on the ring, and
 * one `rotateY(i * step) translateZ(radius)` per panel — which costs no extra
 * bundle weight and composites on the GPU, so it stays smooth on the free tier.
 *
 * Only the ring's own `rotateY` changes per frame, and it is driven by a
 * framer-motion value, so a spin does not re-render React at all. React state
 * updates once per panel crossing, to move the counter and the title.
 *
 * Every value shown is real: the counter tracks the actual list, the title is
 * the actual film, and `statusRight` is passed in by the page from live API
 * data. Nothing here invents a label.
 */

/**
 * Panels are spaced 360/count apart on a full cylinder, so the count decides
 * how much of the arc you can see: at 8 panels the step is 45 degrees and only
 * three are ever near face-on, which reads as three floating cards rather than
 * an arc. Fourteen puts the step at ~26 degrees, so about seven panels are
 * visible and the outer ones foreshorten away into the fade.
 */
const MAX_PANELS = 14
const DEG_PER_SECOND = 6

/** Panel geometry per breakpoint. The radius is widened whenever `count` needs
 *  more room than the base allows, so panels never intersect. Perspective is
 *  kept well clear of the radius: the front panel is magnified by
 *  persp / (persp - radius), and a small gap there would blow it up. */
function geometryFor(width, count) {
  const base =
    width < 640 ? { panelW: 110, panelH: 165, radius: 300, persp: 1400, stageH: 300 }
      : width < 1024 ? { panelW: 148, panelH: 222, radius: 430, persp: 1900, stageH: 370 }
        : { panelW: 176, panelH: 265, radius: 520, persp: 2300, stageH: 430 }
  if (count < 2) return base
  // Chord spacing: the radius needed for `count` panels of this width not to touch.
  const needed = (base.panelW * 1.3) / 2 / Math.tan(Math.PI / count)
  return { ...base, radius: Math.max(base.radius, needed) }
}

function useViewportWidth() {
  const [width, setWidth] = useState(
    () => (typeof window === 'undefined' ? 1280 : window.innerWidth))
  useEffect(() => {
    const onResize = () => setWidth(window.innerWidth)
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])
  return width
}

export default function CarouselHero({
  movies = [],
  loading = false,
  eyebrow,
  title,
  subtitle,
  actions,
  statusRight,
  hrefFor = (m) => `/app/movies/${m.movie_id}`,
}) {
  const reduced = useReducedMotion()
  const width = useViewportWidth()

  const panels = useMemo(() => movies.slice(0, MAX_PANELS), [movies])
  const count = panels.length
  const step = count > 0 ? 360 / count : 0
  // While loading, the ring is filled with MAX_PANELS skeletons, so size it for
  // that count rather than for the empty list.
  const { panelW, panelH, radius, persp, stageH } = geometryFor(width, count || MAX_PANELS)

  const rot = useMotionValue(0)
  const [active, setActive] = useState(0)
  const [autoRotate, setAutoRotate] = useState(true)
  const [held, setHeld] = useState(false)

  const stageRef = useRef(null)
  const drag = useRef(null)

  // The panel facing the camera is the one whose angle cancels the rotation.
  useMotionValueEvent(rot, 'change', (r) => {
    if (!count) return
    const i = ((Math.round(-r / step) % count) + count) % count
    setActive((prev) => (prev === i ? prev : i))
  })

  const spinning = autoRotate && !held && !reduced && count > 1
  useAnimationFrame((_, delta) => {
    if (!spinning) return
    rot.set(rot.get() - (delta / 1000) * DEG_PER_SECOND)
  })

  /** Rotate to a panel by the shortest way round. */
  const goTo = useCallback((index) => {
    if (!count) return
    const target = -index * step
    const current = rot.get()
    const shortest = ((target - current + 180) % 360 + 360) % 360 - 180
    if (reduced) { rot.set(current + shortest); return }
    animate(rot, current + shortest, { duration: 0.7, ease: [0.2, 0.7, 0.3, 1] })
  }, [count, step, rot, reduced])

  const nudge = useCallback((dir) => goTo(((active + dir) % count + count) % count),
    [active, count, goTo])

  // Horizontal wheel / trackpad swipe spins the ring. Vertical wheel is left
  // alone so the page still scrolls normally — hijacking it would trap the
  // reader inside the hero.
  useEffect(() => {
    const el = stageRef.current
    if (!el || count < 2) return undefined
    const onWheel = (e) => {
      if (Math.abs(e.deltaX) <= Math.abs(e.deltaY)) return
      e.preventDefault()
      rot.set(rot.get() - e.deltaX * 0.25)
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [rot, count])

  const onPointerDown = (e) => {
    if (count < 2 || e.button !== 0) return
    drag.current = { x: e.clientX, from: rot.get(), moved: 0 }
    setHeld(true)
    e.currentTarget.setPointerCapture?.(e.pointerId)
  }
  const onPointerMove = (e) => {
    if (!drag.current) return
    const dx = e.clientX - drag.current.x
    drag.current.moved = Math.max(drag.current.moved, Math.abs(dx))
    rot.set(drag.current.from + dx * 0.22)
  }
  const endDrag = (e) => {
    if (!drag.current) return
    e.currentTarget?.releasePointerCapture?.(e.pointerId)
    setTimeout(() => { drag.current = null }, 0)
    setHeld(false)
  }
  /** A drag that travelled should not also open the film it finished on. */
  const swallowClick = (e) => {
    if (drag.current && drag.current.moved > 6) { e.preventDefault(); e.stopPropagation() }
  }

  const onKeyDown = (e) => {
    if (e.key === 'ArrowRight') { e.preventDefault(); nudge(1) }
    if (e.key === 'ArrowLeft') { e.preventDefault(); nudge(-1) }
  }

  const current = panels[active]
  const meta = current
    ? [current.release_year, ...(current.genres || []).slice(0, 2)].filter(Boolean).join('  ·  ')
    : ''

  return (
    <section className="arc-hero">
      <div className="arc-glow" aria-hidden="true" />
      <div className="arc-grid" aria-hidden="true" />

      <div className="arc-copy">
        {eyebrow && <p className="eyebrow">{eyebrow}</p>}
        <h1 className="arc-title display">{title}</h1>
        {subtitle && <p className="arc-sub">{subtitle}</p>}
        {actions && <div className="arc-actions">{actions}</div>}
      </div>

      <div
        ref={stageRef}
        className={`arc-stage${held ? ' is-held' : ''}`}
        style={{ minHeight: stageH, perspective: `${persp}px` }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onClickCapture={swallowClick}
        onKeyDown={onKeyDown}
        onMouseEnter={() => setHeld(true)}
        onMouseLeave={() => { if (!drag.current) setHeld(false) }}
        role="group"
        tabIndex={0}
        aria-label={count
          ? `Featured films. ${count} items, showing ${active + 1}: ${current?.title}. Use the left and right arrow keys.`
          : 'Featured films'}
      >
        <motion.div className="arc-ring" style={{ rotateY: rot }}>
          {loading && count === 0 && Array.from({ length: MAX_PANELS }).map((_, i) => (
            <div
              key={`skeleton-${i}`}
              className="arc-panel is-skeleton"
              style={{
                width: panelW,
                height: panelH,
                transform: `translate(-50%, -50%) rotateY(${i * (360 / MAX_PANELS)}deg) translateZ(${radius}px)`,
              }}
            />
          ))}

          {panels.map((movie, i) => (
            <Link
              key={movie.movie_id}
              to={hrefFor(movie)}
              className={`arc-panel${i === active ? ' is-active' : ''}`}
              style={{
                width: panelW,
                height: panelH,
                transform: `translate(-50%, -50%) rotateY(${i * step}deg) translateZ(${radius}px)`,
              }}
              tabIndex={i === active ? 0 : -1}
              aria-label={`${movie.title}${movie.release_year ? `, ${movie.release_year}` : ''}`}
              draggable={false}
            >
              <Poster movie={movie} rounded="rounded-none" />
              <span className="arc-panel-sheen" aria-hidden="true" />
            </Link>
          ))}
        </motion.div>

        <div className="arc-fade arc-fade-l" aria-hidden="true" />
        <div className="arc-fade arc-fade-r" aria-hidden="true" />
      </div>

      {count > 1 && (
        <>
          <button type="button" className="arc-nav arc-nav-l" onClick={() => nudge(-1)}
                  aria-label="Previous film">
            <ChevronLeft size={18} />
          </button>
          <button type="button" className="arc-nav arc-nav-r" onClick={() => nudge(1)}
                  aria-label="Next film">
            <ChevronRight size={18} />
          </button>
        </>
      )}

      <div className="arc-footer">
        <div className="arc-foot-l">
          <span className="arc-index">
            {String(count ? active + 1 : 0).padStart(2, '0')}
            <em>/{String(count).padStart(2, '0')}</em>
          </span>
          <span className="arc-now">{current?.title || (loading ? 'Loading' : '—')}</span>
          {meta && <span className="arc-meta">{meta}</span>}
        </div>

        <div className="arc-dots" role="tablist" aria-label="Choose a featured film">
          {panels.map((movie, i) => (
            <button
              key={movie.movie_id}
              type="button"
              role="tab"
              aria-selected={i === active}
              aria-label={movie.title}
              className={`arc-dot${i === active ? ' is-on' : ''}`}
              onClick={() => goTo(i)}
            />
          ))}
        </div>

        <div className="arc-foot-r">
          <button
            type="button"
            className="arc-toggle"
            onClick={() => setAutoRotate((v) => !v)}
            aria-pressed={autoRotate}
          >
            Auto rotate: <em>{reduced ? 'off (reduced motion)' : autoRotate ? 'on' : 'off'}</em>
          </button>
          {statusRight && <span className="arc-status">{statusRight}</span>}
        </div>
      </div>
    </section>
  )
}
