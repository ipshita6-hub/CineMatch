import { useEffect, useMemo } from 'react'
import { Link } from 'react-router-dom'
import { Info, Loader2, Search } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { useApi } from '../hooks/useApi'
import { useFitStatus } from '../hooks/useFitStatus'
import { movieApi, recommendationApi, userApi } from '../services/api'
import MovieRow from '../components/MovieRow'
import SpotlightHero from '../components/SpotlightHero'

/**
 * Home.
 *
 * Deliberately not the landing page: that one is a rotating cylinder of
 * posters, this is a single-film spotlight. Same data, different composition.
 *
 * The hero shows whichever list the API actually returned - the account's NeuMF
 * recommendations when it has a fitted embedding, the most-rated films when it
 * does not - and the label says which, so the page never implies
 * personalisation it does not have.
 *
 * Fitting happens on a background worker after onboarding, so this page polls
 * for it and swaps popularity rows for personalised ones on its own.
 */
export default function Discover() {
  const { user } = useAuth()

  const status = useFitStatus()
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

  // The embedding finished fitting in the background: everything computed from
  // the old, unpersonalised state is now stale.
  useEffect(() => {
    if (!status.justFitted) return
    status.acknowledgeFit()
    recs.reload()
    prefs.reload()
  }, [status, recs, prefs])

  const recItems = useMemo(() => recs.data?.items || [], [recs.data])
  const personalised = recs.data?.personalised
  const heroMovies = recItems.length ? recItems : (mostRated.data?.items || [])
  const heroLoading = recs.loading || (recItems.length === 0 && mostRated.loading)

  return (
    <div className="space-y-10">
      <SpotlightHero
        movies={heroMovies}
        loading={heroLoading}
        label={personalised ? 'Featured for you' : 'Most rated'}
        title={user?.username ? `Welcome back, ${user.username}` : 'Welcome back'}
        statusRight={recs.data?.model_used ? `Model: ${recs.data.model_used}` : undefined}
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

      {status.pending && (
        <div className="glass flex items-start gap-3 rounded-xl p-4">
          <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-gold-600" />
          <p className="text-sm text-plum-600">
            {status.fitStatus === 'deferred'
              ? 'The server is briefly low on memory, so your NeuMF embedding is queued. We retry automatically — nothing is lost.'
              : 'Fitting your NeuMF embedding from your ratings. Showing the most-rated films meanwhile; this page updates itself when it lands.'}
          </p>
        </div>
      )}

      {status.fitStatus === 'failed' && (
        <div className="glass flex flex-wrap items-start gap-3 rounded-xl p-4">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <p className="flex-1 text-sm text-plum-600">
            We could not fit your embedding.{status.fitError ? ` ${status.fitError}` : ''}{' '}
            Your ratings are safe and you are seeing popularity picks meanwhile.
          </p>
          <button
            type="button"
            onClick={() => userApi.refit().then(() => status.reload())}
            className="rounded-lg border border-blush-300 px-3 py-1.5 text-xs font-semibold text-plum-600 transition hover:border-accent-500 hover:text-plum-900"
          >
            Try again
          </button>
        </div>
      )}

      {recs.data && !recs.data.personalised && !status.pending && (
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
