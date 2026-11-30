import { Link } from 'react-router-dom'
import Brand from '../components/Brand'
import { useApi } from '../hooks/useApi'
import { movieApi } from '../services/api'
import CarouselHero from '../components/CarouselHero'

/**
 * The public entry page.
 *
 * Nobody is signed in, so there is nothing to personalise with: the carousel
 * shows the most-rated films in the catalog, and the copy says so rather than
 * implying these are picks for the visitor. A panel leads to registration,
 * because the movie pages live behind the auth guard.
 */
export default function Landing() {
  const { data: featured, loading } = useApi(
    () => movieApi.list({ sort: 'popularity', page_size: 12, min_ratings: 10000 }), [])

  return (
    <div className="min-h-screen px-3 pb-10 sm:px-5">
      <header className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-x-3 gap-y-2 px-1 py-5">
        <Brand />
        <div className="flex shrink-0 items-center gap-1.5">
          <Link to="/login" className="rounded-lg px-3 py-2 text-sm font-semibold text-plum-600 transition hover:text-plum-900 sm:px-4">
            Sign in
          </Link>
          <Link to="/register" className="rounded-lg bg-accent-500 px-3 py-2 text-sm font-semibold text-black transition hover:bg-accent-400 sm:px-4">
            Create account
          </Link>
        </div>
      </header>

      <div className="mx-auto max-w-7xl">
        <CarouselHero
          movies={featured?.items || []}
          loading={loading}
          eyebrow="MovieLens 20M · Neural collaborative filtering"
          title={<>Step into your <em>next obsession</em></>}
          subtitle="CineMatch learns your taste from 20 million real ratings and surfaces the films you have not seen yet. Drag, swipe or tap a poster to explore."
          statusRight={featured?.total != null ? `Catalog: ${featured.total.toLocaleString()}` : undefined}
          hrefFor={() => '/register'}
          actions={(
            <>
              <Link
                to="/register"
                className="rounded-full bg-accent-500 px-6 py-2.5 font-mono text-xs font-semibold uppercase tracking-[.14em] text-black transition hover:bg-accent-400"
              >
                Start rating
              </Link>
              <Link
                to="/login"
                className="rounded-full border border-white/25 px-6 py-2.5 font-mono text-xs font-semibold uppercase tracking-[.14em] text-plum-700 transition hover:border-accent-500 hover:text-accent-300"
              >
                Sign in
              </Link>
            </>
          )}
        />
      </div>
    </div>
  )
}
