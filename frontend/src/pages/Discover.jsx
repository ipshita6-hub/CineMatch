import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import { ArrowUpRight, Info, Search } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { useApi } from '../hooks/useApi'
import { movieApi, recommendationApi, userApi } from '../services/api'
import MovieRow from '../components/MovieRow'
import CarouselHero from '../components/CarouselHero'

/**
 * Home.
 *
 * The hero is a 3D carousel of real poster artwork, built from whichever list
 * the API actually returned: the account's NeuMF recommendations when it has a
 * fitted embedding, and the most-rated films when it does not. The eyebrow,
 * the subtitle and the model tag all change with that, so the page never
 * implies personalisation it does not have.
 */
export default function Discover() {
  const { user } = useAuth()

  const status = useApi(() => userApi.status(), [])
  const recs = useApi(() => recommendationApi.mine({ limit: 18, model: 'neumf' }), [])
  const mostRated = useApi(() => movieApi.list({ sort: 'popularity', page_size: 18 }), [])
  const topRated = useApi(() => movieApi.list({ sort: 'rating', page_size: 18, min_ratings: 5000 }), [])
  const recent = useApi(() => movieApi.list({ sort: 'year', page_size: 18, min_ratings: 500 }), [])
  const prefs = useApi(() => userApi.preferences(), [])

  const favouriteGenre = prefs.data?.preferred_genres?.[0]
  const byGenre = useApi(
    () => movieApi.list({ genre: favouriteGenre, sort: 'popularity', page_size: 18 }),
    [favouriteGenre], { enabled: Boolean(favouriteGenre) },
  )

  const recItems = useMemo(() => recs.data?.items || [], [recs.data])
  const personalised = recs.data?.personalised
  const heroMovies = recItems.length ? recItems : (mostRated.data?.items || [])
  const heroLoading = recs.loading || (recItems.length === 0 && mostRated.loading)

  return (
    <div className="space-y-10">
      <CarouselHero
        movies={heroMovies}
        loading={heroLoading}
        eyebrow={personalised ? 'Featured for you' : 'Most rated'}
        title={<>Step into your <em>next obsession</em></>}
        subtitle={personalised
          ? `Drawn from your own recommendations${user?.username ? `, ${user.username}` : ''}. Drag, swipe or tap a poster to open it.`
          : 'The most-rated films in the catalog. Rate a few and this becomes yours. Drag, swipe or tap a poster to open it.'}
        statusRight={recs.data?.model_used ? `Model: ${recs.data.model_used}` : undefined}
        actions={(
          <>
            <Link
              to="/app/recommendations"
              className="flex items-center gap-2 rounded-full bg-accent-500 px-6 py-2.5 font-mono text-xs font-semibold uppercase tracking-[.14em] text-black transition hover:bg-accent-400"
            >
              Explore your picks <ArrowUpRight size={15} />
            </Link>
            <Link
              to="/app/movies"
              className="rounded-full border border-white/25 px-6 py-2.5 font-mono text-xs font-semibold uppercase tracking-[.14em] text-plum-700 transition hover:border-accent-500 hover:text-accent-300"
            >
              Browse the catalog
            </Link>
          </>
        )}
      />

      <div className="cinema-data-grid">
        <div>
          <span>THE COLLECTION</span>
          <strong>{mostRated.data?.total != null ? mostRated.data.total.toLocaleString() : '—'}</strong>
          <small>Movies in the catalog</small>
        </div>
        <div>
          <span>YOUR DISCOVERY</span>
          <strong>{recs.data?.items?.length ?? '—'}</strong>
          <small>Recommendations in this selection</small>
        </div>
        <div>
          <span>THE ENGINE</span>
          <strong>NeuMF</strong>
          <small>Personalised movie discovery</small>
        </div>
      </div>

      <div className="dashboard-context flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-plum-500">
          {status.data?.method ? `Personalisation method: ${status.data.method}` : 'Curated from the MovieLens catalog'}
        </p>
        <Link
          to="/app/movies"
          className="flex items-center gap-2 rounded-lg border border-blush-300 px-4 py-2 text-sm font-semibold text-plum-600 transition hover:border-accent-500 hover:text-plum-900"
        >
          <Search className="h-4 w-4" /> Search the catalog
        </Link>
      </div>

      {recs.data && !recs.data.personalised && (
        <div className="glass flex items-start gap-3 rounded-xl p-4">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-gold-600" />
          <p className="text-sm text-plum-600">
            {recs.data.fallback_reason || 'Showing popularity-based results, not personalised ones.'}{' '}
            <Link to="/app/movies" className="font-semibold text-rose-700 underline">Rate a few movies</Link>{' '}
            to fit your embedding.
          </p>
        </div>
      )}

      <MovieRow
        title={personalised ? 'Top picks for you' : 'Popular right now'}
        subtitle={recs.data ? `${recs.data.model_used} · generated in ${recs.data.generated_in_ms} ms` : undefined}
        movies={recItems} loading={recs.loading} error={recs.error} onRetry={recs.reload}
        showScore showRank emptyHint="Rate a few movies to unlock personalised recommendations."
      />

      <MovieRow title="Most rated in the dataset" subtitle="Ranked by number of training ratings"
        movies={mostRated.data?.items} loading={mostRated.loading} error={mostRated.error} onRetry={mostRated.reload} />

      <MovieRow title="Highest rated" subtitle="Average rating, among movies with 5,000+ ratings"
        movies={topRated.data?.items} loading={topRated.loading} error={topRated.error} onRetry={topRated.reload} />

      {favouriteGenre && (
        <MovieRow title={`Because you like ${favouriteGenre}`} subtitle="Genre collection from your preferences"
          movies={byGenre.data?.items} loading={byGenre.loading} error={byGenre.error} onRetry={byGenre.reload} />
      )}

      <MovieRow title="Newest in the catalog" subtitle="By release year recorded in MovieLens"
        movies={recent.data?.items} loading={recent.loading} error={recent.error} onRetry={recent.reload} />
    </div>
  )
}
