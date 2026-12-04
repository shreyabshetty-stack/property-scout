import { useCallback, useEffect, useRef, useState } from "react";
import { CalendarCheck, Check, Compass, Copy, ListChecks, Plus, Train, X } from "lucide-react";
import type { SessionState, ShortlistItem } from "../types";

const MUST_HAVE_LABELS: Record<string, string> = {
  covered_parking: "Parking",
  balcony: "Balcony",
  lift: "Lift",
  power_backup: "Power backup",
  gym: "Gym",
  security: "Security",
  pet_friendly: "Pet-friendly",
};

function formatRent(rent: number): string {
  return `₹${rent.toLocaleString("en-IN")}`;
}

function formatSlot(slotIso: string | null): string {
  if (!slotIso) return "";
  const d = new Date(slotIso);
  if (Number.isNaN(d.getTime())) return slotIso;
  return d.toLocaleString("en-IN", {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  });
}

function metroLine(item: ShortlistItem): string | null {
  const snap = item.osm_snapshot;
  if (snap.status !== "ok") return null;
  if (!snap.nearest_metro) return "No metro within 2.5 km";
  return `${snap.nearest_metro.walk_min} min walk to ${snap.nearest_metro.name.replace(/ Metro$/, "")}`;
}

interface SummaryProps {
  state: SessionState | null;
  onFocusListing: (listingId: string) => void;
}

interface SidebarProps extends SummaryProps {
  onNewSearch: () => void;
}

/** Desktop rail. Phones get the same SearchSummary in a bottom sheet (see App). */
export function Sidebar({ state, onNewSearch, onFocusListing }: SidebarProps) {
  return (
    <aside
      aria-label="Your search"
      className="hidden w-[272px] shrink-0 flex-col border-r border-black/[0.08] bg-[#f6f3f5] rail:flex"
    >
      <div className="flex items-center justify-between gap-2 px-4 pb-3 pt-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#012d1d] text-white">
            <Compass aria-hidden="true" className="h-4 w-4" />
          </div>
          <span className="text-[13px] font-semibold tracking-[-0.015em] text-[#1b1b1d]">Property Scout</span>
        </div>
        <button
          type="button"
          onClick={onNewSearch}
          title="Start a new search"
          className="press focus-ring inline-flex min-h-[34px] items-center gap-1 rounded-lg px-2.5 text-xs font-medium text-[#414844] hover:bg-black/[0.05] hover:text-[#1b1b1d]"
        >
          <Plus aria-hidden="true" className="h-3.5 w-3.5" />
          New
        </button>
      </div>
      <div className="flex-1 overflow-y-auto px-4 pb-6 pt-2">
        <SearchSummary state={state} onFocusListing={onFocusListing} idPrefix="sb" />
      </div>
    </aside>
  );
}

/** What the renter needs at a glance: what the agent heard, what it found, and what is booked. */
export function SearchSummary({ state, onFocusListing, idPrefix }: SummaryProps & { idPrefix: string }) {
  const prefs = state?.preferences;
  const shortlist = state?.shortlist ?? [];
  const booking = state?.booking;
  const bookedItem = shortlist.find((i) => i.listing_id === booking?.listing_id);
  const hasSearch = Boolean(prefs && (prefs.neighborhoods.length || prefs.bhk || prefs.max_rent_inr || prefs.must_haves.length));

  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const t = window.setTimeout(() => setCopied(false), 1600);
    return () => window.clearTimeout(t);
  }, [copied]);

  const copyCode = async () => {
    if (!booking?.confirmation_code) return;
    try {
      await navigator.clipboard.writeText(booking.confirmation_code);
      setCopied(true);
    } catch {
      // clipboard blocked: the code stays visible and selectable
    }
  };

  return (
    <div className="space-y-6 text-xs">
        {/* What the agent has recorded */}
        <section aria-labelledby={`${idPrefix}-search`}>
          <h2 id={`${idPrefix}-search`} className="mb-2 text-[13px] font-semibold text-[#1b1b1d]">
            Your search
          </h2>
          {hasSearch && prefs ? (
            <dl className="space-y-1.5 text-[#414844]">
              {[
                ["Area", prefs.neighborhoods.join(", ") || "Any"],
                ["Bedrooms", prefs.bhk ? `${prefs.bhk} BHK` : "Any"],
                ["Budget", prefs.max_rent_inr ? `Up to ${formatRent(prefs.max_rent_inr)}` : "Any"],
                ...(prefs.commute_point ? [["Commute to", prefs.commute_point]] : []),
              ].map(([label, value]) => (
                <div key={label} className="flex items-baseline justify-between gap-3">
                  <dt>{label}</dt>
                  <dd key={value} className="animate-status-in truncate text-right font-medium text-[#1b1b1d] tabular-nums">
                    {value}
                  </dd>
                </div>
              ))}
              {prefs.must_haves.length > 0 && (
                <div className="flex flex-wrap gap-1 pt-1.5">
                  {prefs.must_haves.map((m) => (
                    <span
                      key={m}
                      className="animate-status-in rounded-full border border-black/[0.08] bg-white px-2 py-0.5 text-[11px] font-medium text-[#414844]"
                    >
                      {MUST_HAVE_LABELS[m] ?? m.replace(/_/g, " ")}
                    </span>
                  ))}
                </div>
              )}
            </dl>
          ) : (
            <p className="leading-relaxed text-[#5b625e]">
              Tell Property Scout the area, bedrooms and budget you want. What it hears shows up here.
            </p>
          )}
        </section>

        {/* What it found */}
        <section aria-labelledby={`${idPrefix}-shortlist`}>
          <h2 id={`${idPrefix}-shortlist`} className="mb-2 flex items-baseline justify-between text-[13px] font-semibold text-[#1b1b1d]">
            Shortlist
            {shortlist.length > 0 && (
              <span key={shortlist.length} className="animate-status-in text-xs font-medium text-[#5b625e] tabular-nums">
                {shortlist.length}
              </span>
            )}
          </h2>
          {shortlist.length > 0 ? (
            <ul className="-mx-2 space-y-0.5">
              {shortlist.map((item, i) => {
                const metro = metroLine(item);
                const isBooked = item.listing_id === booking?.listing_id && Boolean(booking?.confirmation_code);
                return (
                  <li key={item.listing_id} className="animate-rise-in" style={{ "--i": i } as React.CSSProperties}>
                    <button
                      type="button"
                      onClick={() => onFocusListing(item.listing_id)}
                      className="press focus-ring w-full rounded-xl px-2 py-2 text-left hover:bg-white"
                    >
                      <span className="flex items-baseline justify-between gap-2">
                        <span className="truncate font-medium text-[#1b1b1d]">{item.listing.society_name}</span>
                        <span className="shrink-0 font-semibold text-[#012d1d] tabular-nums">
                          {formatRent(item.listing.rent_inr)}
                        </span>
                      </span>
                      <span className="mt-0.5 flex items-center justify-between gap-2 text-[11px] text-[#5b625e]">
                        <span className="truncate">
                          {item.listing.bedrooms_bhk} BHK · {item.listing.neighborhood}
                        </span>
                        {isBooked && (
                          <span className="shrink-0 rounded-full bg-[#c1ecd4] px-1.5 py-px text-[10px] font-semibold text-[#0e5138]">
                            Booked
                          </span>
                        )}
                      </span>
                      {metro && (
                        <span className="mt-0.5 flex items-center gap-1 text-[11px] text-[#5b625e]">
                          <Train aria-hidden="true" className="h-3 w-3 shrink-0" />
                          <span className="truncate">{metro}</span>
                        </span>
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="leading-relaxed text-[#5b625e]">
              {hasSearch ? "Say “show me homes” when you're ready." : "Homes that match your search appear here."}
            </p>
          )}
        </section>

        {/* What is booked */}
        {booking?.confirmation_code && (
          <section aria-labelledby={`${idPrefix}-visit`} className="animate-rise-in">
            <h2 id={`${idPrefix}-visit`} className="mb-2 flex items-center gap-1.5 text-[13px] font-semibold text-[#1b1b1d]">
              <CalendarCheck aria-hidden="true" className="h-3.5 w-3.5 text-[#1b4332]" />
              Site visit
            </h2>
            <div className="space-y-1 text-[#414844]">
              <p className="font-medium text-[#1b1b1d]">{bookedItem?.listing.society_name ?? booking.listing_id}</p>
              <p className="tabular-nums">{formatSlot(booking.slot_iso)}</p>
              <button
                type="button"
                onClick={copyCode}
                aria-label={`Copy confirmation code ${booking.confirmation_code}`}
                className="press focus-ring mt-1 inline-flex min-h-[32px] items-center gap-1.5 rounded-lg border border-black/[0.08] bg-white px-2.5 font-mono text-[11px] font-semibold text-[#012d1d] hover:border-[#95d4b3]"
              >
                {booking.confirmation_code}
                {copied ? (
                  <Check key="copied" aria-hidden="true" className="orb-icon h-3 w-3 text-[#1b4332]" />
                ) : (
                  <Copy key="copy" aria-hidden="true" className="orb-icon h-3 w-3 text-[#5b625e]" />
                )}
              </button>
              <span aria-live="polite" className="sr-only">
                {copied ? "Copied" : ""}
              </span>
            </div>
          </section>
        )}
    </div>
  );
}

/**
 * Phones: the same summary in a bottom sheet, opened from the header. Native <dialog> gives
 * focus containment, Escape to close and a backdrop; it slides up from the thumb zone.
 */
export function MobileSummarySheet({ state, onFocusListing }: SummaryProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [closing, setClosing] = useState(false);
  const count = state?.shortlist.length ?? 0;
  const booked = Boolean(state?.booking.confirmation_code);

  const close = useCallback((after?: () => void) => {
    const dialog = dialogRef.current;
    if (!dialog?.open) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    setClosing(true);
    window.setTimeout(() => {
      dialog.close();
      setClosing(false);
      after?.();
    }, reduce ? 0 : 200);
  }, []);

  return (
    <>
      <button
        type="button"
        onClick={() => dialogRef.current?.showModal()}
        aria-haspopup="dialog"
        aria-label={`Your search${count ? `, ${count} shortlisted` : ""}${booked ? ", visit booked" : ""}`}
        className="press focus-ring relative inline-flex min-h-[40px] items-center gap-1.5 rounded-lg border border-black/[0.08] bg-[#f6f3f5] px-2.5 text-xs font-medium text-[#1b1b1d] hover:bg-black/[0.06] rail:hidden"
      >
        <ListChecks aria-hidden="true" className="h-4 w-4" />
        Search
        {count > 0 && (
          <span
            key={count}
            className="animate-status-in min-w-[18px] rounded-full bg-[#012d1d] px-1.5 text-center text-[10px] font-semibold leading-[18px] text-white tabular-nums"
          >
            {count}
          </span>
        )}
        {booked && (
          <span aria-hidden="true" className="absolute -right-1 -top-1 h-2.5 w-2.5 rounded-full bg-[#2c694e] ring-2 ring-white" />
        )}
      </button>

      <dialog
        ref={dialogRef}
        className="sheet"
        data-closing={closing}
        aria-labelledby="sheet-search"
        onCancel={(e) => {
          e.preventDefault();
          close();
        }}
        onClick={(e) => {
          if (e.target === e.currentTarget) close(); // tap on the backdrop
        }}
      >
        <div className="sheet-panel">
          <div className="relative mb-2 flex h-11 items-center justify-center">
            <span aria-hidden="true" className="h-1 w-10 rounded-full bg-black/15" />
            <button
              type="button"
              onClick={() => close()}
              aria-label="Close"
              className="press focus-ring absolute right-0 top-0 inline-flex h-11 w-11 items-center justify-center rounded-full text-[#414844] hover:bg-black/[0.05]"
            >
              <X aria-hidden="true" className="h-5 w-5" />
            </button>
          </div>
          <SearchSummary
            state={state}
            idPrefix="sheet"
            onFocusListing={(id) => close(() => onFocusListing(id))}
          />
        </div>
      </dialog>
    </>
  );
}
