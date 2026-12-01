import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowUpRight } from 'lucide-react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import Poster from './Poster'
import { Counter, SectionMarker } from './Furniture'

/**
 * The signed-in home hero: one film, full width, corner-pinned copy.
 *
 * Deliberately the structural opposite of the landing page's rotating poster
 * cylinder — a single wide backdrop still instead of a drum of posters, copy
 * anchored left instead of centred, and a thumbnail strip instead of a spinning
 * ring. The two pages should not read as the same page.
 *
 * It is built almost entirely from CSS that already existed in index.css and had
 * never been rendered: .dashboard-feature, .feature-backdrop, .feature-grid,
 * .feature-title, .feature-label, .feature-poster and the two .hero-orbit rings.
 *
 * Every value shown is real. The counter tracks the actual list, the label says
 * where the list came from, and nothing is invented when a field is missing.
 */
export default function SpotlightHero({
  movies = [],
  loading = false,
  label,
  title,
  statusRight,
  autoAdvanceMs = 9000,
}) {
  const reduced = useReducedMotion()
  const items = useMemo(() => movies.slice(0, 6), [movies])
  const [selected, setSelected] = useState(0)
  // Clamp during render rather than resetting in an effect: the list can shrink
  // when recommendations arrive and replace the popularity fallback, and an
  // effect would render one frame with an out-of-range index first.
  const index = items.length ? Math.min(selected, items.length - 1) : 0

  useEffect(() => {
    if (reduced || items.length < 2 || !autoAdvanceMs) return undefined
    const timer = setInterval(
      () => setSelected((i) => (i + 1) % items.length), autoAdvanceMs)
    return () => clearInterval(timer)
  }, [reduced, items.length, autoAdvanceMs])

  const featured = items[index]
  const art = featured?.backdrop_url || featured?.poster_url
  // MovieLens titles carry the year ("Pulp Fiction (1994)") and the meta line
  // below prints it again, so drop it from the headline when both are shown.
  const headline = featured?.release_year
    ? (featured.title || '').replace(/\s*\((?:19|20)\d{2}\)\s*$/, '').trim() || featured.title
    : featured?.title
  const meta = featured
    ? [featured.release_year, ...(featured.genres || []).slice(0, 3)].filter(Boolean).join('  ·  ')
    : ''

  return (
    <section className="dashboard-feature flex flex-col rounded-3xl px-6 pb-7 pt-7 sm:px-10">
      <AnimatePresence initial={false}>
        {art && (
          <motion.div
            key={featured.movie_id}
            className="feature-backdrop"
            style={{ backgroundImage: `url("${art}")` }}
            initial={{ opacity: 0, scale: reduced ? 1 : 1.06 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: reduced ? 0 : 0.8 }}
            aria-hidden="true"
          />
        )}
      </AnimatePresence>
      <div className="feature-grid" aria-hidden="true" />
      <div className="hero-orbit" aria-hidden="true" />
      <div className="hero-orbit hero-orbit-two" aria-hidden="true" />

      {featured && (
        <motion.div
          key={`poster-${featured.movie_id}`}
          className="feature-poster hidden lg:block"
          initial={reduced ? false : { opacity: 0, y: 24, rotate: 4 }}
          animate={{ opacity: 1, y: 0, rotate: 0 }}
          transition={{ duration: 0.7 }}
        >
          <Poster movie={featured} rounded="rounded-2xl" />
        </motion.div>
      )}

      <div className="flex items-start justify-between gap-4">
        {label && <p className="feature-label">{label}</p>}
        <div className="flex items-center gap-4">
          <SectionMarker letter="A" />
          <Counter index={index} total={items.length} />
        </div>
      </div>

      <div className="flex-1" />

      <div className="max-w-3xl">
        {title && <p className="eyebrow mb-3">{title}</p>}
        <motion.h1
          key={featured?.movie_id || 'empty'}
          className="feature-title display text-4xl sm:text-5xl lg:text-6xl"
          initial={reduced ? false : { opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5 }}
        >
          {headline || (loading ? 'Loading your picks' : <>Nothing to show <em>yet</em></>)}
        </motion.h1>
        {meta && <p className="mono-tag mt-4">{meta}</p>}
        {featured?.overview && (
          <p className="mt-4 line-clamp-3 max-w-xl text-sm leading-relaxed text-plum-600">
            {featured.overview}
          </p>
        )}
        <div className="mt-6 flex flex-wrap gap-3">
          {featured && (
            <Link
              to={`/app/movies/${featured.movie_id}`}
              className="flex items-center gap-2 rounded-full bg-accent-500 px-6 py-2.5 font-mono text-xs font-semibold uppercase tracking-[.14em] text-black transition hover:bg-accent-400"
            >
              Open this film <ArrowUpRight size={15} />
            </Link>
          )}
          <Link
            to="/app/recommendations"
            className="rounded-full border border-white/25 px-6 py-2.5 font-mono text-xs font-semibold uppercase tracking-[.14em] text-plum-700 transition hover:border-accent-500 hover:text-accent-300"
          >
            All your picks
          </Link>
        </div>
      </div>

      <div className="mt-7 flex items-end justify-between gap-4">
        <div className="feature-selector no-scrollbar flex gap-2 overflow-x-auto pb-1 pt-2"
             aria-label="Choose a featured film">
          {items.map((movie, i) => (
            <button
              key={movie.movie_id}
              type="button"
              onClick={() => setSelected(i)}
              aria-label={`Feature ${movie.title}`}
              aria-pressed={i === index}
              className={`h-16 w-11 shrink-0 overflow-hidden rounded-lg border-2 transition duration-300 hover:-translate-y-1 ${
                i === index
                  ? 'border-accent-500 shadow-[0_0_18px_rgba(232,184,75,.45)]'
                  : 'border-transparent opacity-55 hover:opacity-100'
              }`}
            >
              <Poster movie={movie} rounded="rounded-md" />
            </button>
          ))}
          {loading && items.length === 0 && Array.from({ length: 6 }).map((_, i) => (
            <div key={`sk-${i}`} className="skeleton h-16 w-11 shrink-0 rounded-lg" />
          ))}
        </div>
        {statusRight && <span className="arc-status shrink-0">{statusRight}</span>}
      </div>
    </section>
  )
}
