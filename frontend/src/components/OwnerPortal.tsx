import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Building2,
  CalendarCheck,
  Check,
  Clock,
  Plus,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";
import {
  createOwnerListing,
  fetchOwnerBookings,
  fetchOwnerListings,
  toggleOwnerListing,
  updateBookingStatus,
} from "../api";
import type { OwnerBooking, OwnerListing, OwnerListingCreatePayload } from "../types";

const INITIAL_FORM: OwnerListingCreatePayload = {
  neighborhood: "Koramangala",
  sub_locality: "",
  society_name: "",
  rent_inr: 32000,
  deposit_inr: 100000,
  bedrooms_bhk: 2,
  sqft: 1050,
  furnishing: "Semi-Furnished",
  amenities: ["parking", "power backup"],
  pet_friendly: false,
};

type AreaFilter = "All" | "Koramangala" | "Indiranagar" | "HSR Layout";

export function OwnerPortal() {
  const [listings, setListings] = useState<OwnerListing[]>([]);
  const [totalActive, setTotalActive] = useState(0);
  const [maxListings, setMaxListings] = useState(15);
  const [bookings, setBookings] = useState<OwnerBooking[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [showAddForm, setShowAddForm] = useState(false);
  const [areaFilter, setAreaFilter] = useState<AreaFilter>("All");
  const [form, setForm] = useState<OwnerListingCreatePayload>(INITIAL_FORM);
  const [amenitiesText, setAmenitiesText] = useState("parking, power backup");

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [listingsRes, bookingsRes] = await Promise.all([
        fetchOwnerListings(),
        fetchOwnerBookings(),
      ]);
      setListings(listingsRes.listings);
      setTotalActive(listingsRes.total_active);
      setMaxListings(listingsRes.max_listings);
      setBookings(bookingsRes.bookings);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load owner portal data");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const pendingCount = useMemo(
    () => bookings.filter((b) => b.status === "pending").length,
    [bookings]
  );

  const areaCounts = useMemo(() => {
    const counts: Record<AreaFilter, number> = {
      All: listings.length,
      Koramangala: 0,
      Indiranagar: 0,
      "HSR Layout": 0,
    };
    for (const l of listings) {
      if (l.neighborhood in counts) {
        counts[l.neighborhood as Exclude<AreaFilter, "All">] += 1;
      }
    }
    return counts;
  }, [listings]);

  const filteredListings = useMemo(() => {
    if (areaFilter === "All") return listings;
    return listings.filter((l) => l.neighborhood === areaFilter);
  }, [listings, areaFilter]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const amenities = amenitiesText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      await createOwnerListing({ ...form, amenities });
      setForm(INITIAL_FORM);
      setAmenitiesText("parking, power backup");
      setShowAddForm(false);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add listing");
    } finally {
      setSubmitting(false);
    }
  };

  const handleToggle = async (listing: OwnerListing) => {
    setError(null);
    try {
      await toggleOwnerListing(listing.listing_id, !listing.is_active);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update listing status");
    }
  };

  const handleBookingAction = async (
    code: string,
    status: "confirmed" | "cancelled"
  ) => {
    setError(null);
    try {
      await updateBookingStatus(code, status);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update booking");
    }
  };

  return (
    <div className="flex-1 overflow-y-auto bg-[#fcf8fb] px-4 py-6 sm:px-8">
      <div className="mx-auto max-w-6xl space-y-7">
        {/* Stitch Owner Header */}
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-1.5">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[#c1ecd4] px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-[0.06em] text-[#0e5138]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#0e5138]" />
              Direct Owner Verification Active
            </span>
            <h2 className="text-[26px] font-semibold tracking-[-0.02em] text-[#1b1b1d]">
              Owner Management Portal
            </h2>
            <p className="text-[13px] text-[#414844]">
              Real-time site visit requests, Zero-PII verified inventory, and live availability across Bengaluru.
            </p>
          </div>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={loadData}
              disabled={loading}
              className="focus-ring inline-flex min-h-[42px] items-center gap-1.5 rounded-xl border border-black/[0.08] bg-white px-4 text-[12px] font-medium text-[#1b1b1d] shadow-2xs transition hover:bg-[#f6f3f5] disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh Stream
            </button>
            <button
              type="button"
              onClick={() => setShowAddForm((v) => !v)}
              disabled={totalActive >= maxListings && !showAddForm}
              className="focus-ring inline-flex min-h-[42px] items-center gap-1.5 rounded-xl bg-[#012d1d] px-4 text-[12px] font-semibold text-white shadow-2xs transition hover:bg-[#1b4332] disabled:opacity-50"
            >
              <Plus className="h-4 w-4" />
              Add New Listing
            </button>
          </div>
        </div>

        {/* KPI Summary Strip */}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className="rounded-2xl border border-black/[0.06] bg-white p-4 shadow-2xs">
            <p className="text-[10px] font-semibold uppercase tracking-[0.06em] text-[#717973]">
              Active Inventory
            </p>
            <div className="mt-1.5 flex items-baseline gap-2">
              <span className="tabular-nums text-[22px] font-semibold text-[#1b1b1d]">
                {totalActive}
              </span>
              <span className="tabular-nums text-[12px] text-[#717973]">
                / {maxListings} Listed
              </span>
            </div>
          </div>

          <div className="rounded-2xl border border-black/[0.06] bg-white p-4 shadow-2xs">
            <p className="text-[10px] font-semibold uppercase tracking-[0.06em] text-[#717973]">
              Visit Requests
            </p>
            <div className="mt-1.5 flex items-center justify-between gap-2">
              <span className="tabular-nums text-[22px] font-semibold text-[#1b1b1d]">
                {bookings.length}
              </span>
              {pendingCount > 0 && (
                <span className="rounded-full bg-[#c1ecd4] px-2 py-0.5 text-[10px] font-semibold text-[#0e5138]">
                  {pendingCount} Action Req.
                </span>
              )}
            </div>
          </div>

          <div className="rounded-2xl border border-black/[0.06] bg-white p-4 shadow-2xs">
            <p className="text-[10px] font-semibold uppercase tracking-[0.06em] text-[#717973]">
              Verified Clusters
            </p>
            <div className="mt-1.5 flex items-baseline gap-2">
              <span className="tabular-nums text-[22px] font-semibold text-[#1b1b1d]">3</span>
              <span className="truncate text-[11px] text-[#717973]">
                Koramangala · Indiranagar · HSR
              </span>
            </div>
          </div>

          <div className="rounded-2xl border border-black/[0.06] bg-white p-4 shadow-2xs">
            <p className="text-[10px] font-semibold uppercase tracking-[0.06em] text-[#717973]">
              PII &amp; Grounding
            </p>
            <div className="mt-1.5 flex items-baseline gap-2">
              <span className="tabular-nums text-[22px] font-semibold text-[#0e5138]">100%</span>
              <span className="text-[11px] text-[#717973]">Zero-PII Verified</span>
            </div>
          </div>
        </div>

        {error && (
          <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-[13px] text-red-700">
            {error}
          </div>
        )}

        {/* Add New Rental Property Form */}
        {showAddForm && (
          <form
            onSubmit={handleCreate}
            className="rounded-2xl border border-black/[0.08] bg-white p-6 shadow-2xs space-y-5"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-black/[0.06] pb-3">
              <div>
                <h3 className="text-[16px] font-semibold text-[#1b1b1d]">
                  Add New Rental Property
                </h3>
                <p className="text-[12px] text-[#717973]">
                  Publish directly to the live Renter Scout shortlist inventory.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <span className="inline-flex items-center gap-1 rounded-full bg-[#f6f3f5] px-3 py-1 text-[11px] font-medium text-[#414844]">
                  <ShieldCheck className="h-3.5 w-3.5 text-[#0e5138]" />
                  Zero-PII Verified
                </span>
                <button
                  type="button"
                  onClick={() => setShowAddForm(false)}
                  className="focus-ring rounded-lg p-1.5 text-[#717973] hover:bg-[#f6f3f5]"
                  aria-label="Close form"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#414844]">Micro-Market Cluster</span>
                <select
                  value={form.neighborhood}
                  onChange={(e) =>
                    setForm((f) => ({
                      ...f,
                      neighborhood: e.target.value as OwnerListingCreatePayload["neighborhood"],
                    }))
                  }
                  className="focus-ring w-full rounded-xl border border-black/[0.08] bg-[#f6f3f5] px-3 py-2.5 text-[13px] text-[#1b1b1d]"
                >
                  <option value="Koramangala">Koramangala</option>
                  <option value="Indiranagar">Indiranagar</option>
                  <option value="HSR Layout">HSR Layout</option>
                </select>
              </label>

              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#414844]">Sub-locality / Street</span>
                <input
                  required
                  value={form.sub_locality}
                  onChange={(e) => setForm((f) => ({ ...f, sub_locality: e.target.value }))}
                  placeholder="e.g. 4th Block, 17th Main Rd"
                  className="focus-ring w-full rounded-xl border border-black/[0.08] bg-[#f6f3f5] px-3 py-2.5 text-[13px] text-[#1b1b1d]"
                />
              </label>

              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#414844]">Society / Building Name</span>
                <input
                  required
                  value={form.society_name}
                  onChange={(e) => setForm((f) => ({ ...f, society_name: e.target.value }))}
                  placeholder="e.g. Oakwood Residency"
                  className="focus-ring w-full rounded-xl border border-black/[0.08] bg-[#f6f3f5] px-3 py-2.5 text-[13px] text-[#1b1b1d]"
                />
              </label>

              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#414844]">Monthly Rent (INR)</span>
                <input
                  type="number"
                  required
                  min={5000}
                  max={500000}
                  value={form.rent_inr}
                  onChange={(e) => setForm((f) => ({ ...f, rent_inr: Number(e.target.value) }))}
                  className="focus-ring tabular-nums w-full rounded-xl border border-black/[0.08] bg-[#f6f3f5] px-3 py-2.5 text-[13px] text-[#1b1b1d]"
                />
              </label>

              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#414844]">Security Deposit (INR)</span>
                <input
                  type="number"
                  required
                  min={0}
                  value={form.deposit_inr}
                  onChange={(e) => setForm((f) => ({ ...f, deposit_inr: Number(e.target.value) }))}
                  className="focus-ring tabular-nums w-full rounded-xl border border-black/[0.08] bg-[#f6f3f5] px-3 py-2.5 text-[13px] text-[#1b1b1d]"
                />
              </label>

              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#414844]">Built-up Area (Sq.ft)</span>
                <input
                  type="number"
                  min={200}
                  value={form.sqft ?? ""}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, sqft: e.target.value ? Number(e.target.value) : null }))
                  }
                  className="focus-ring tabular-nums w-full rounded-xl border border-black/[0.08] bg-[#f6f3f5] px-3 py-2.5 text-[13px] text-[#1b1b1d]"
                />
              </label>
            </div>

            {/* Segmented BHK & Furnishing */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <span className="text-[11px] font-medium text-[#414844]">Layout Configuration</span>
                <div className="grid grid-cols-4 gap-2">
                  {[1, 2, 3, 4].map((bhk) => (
                    <button
                      key={bhk}
                      type="button"
                      onClick={() => setForm((f) => ({ ...f, bedrooms_bhk: bhk }))}
                      className={`focus-ring rounded-xl border py-2 text-[12px] font-medium transition-colors ${
                        form.bedrooms_bhk === bhk
                          ? "border-[#012d1d] bg-[#012d1d] text-white"
                          : "border-black/[0.08] bg-[#f6f3f5] text-[#414844] hover:bg-[#f0edef]"
                      }`}
                    >
                      {bhk} BHK
                    </button>
                  ))}
                </div>
              </div>

              <div className="space-y-1.5">
                <span className="text-[11px] font-medium text-[#414844]">Furnishing Condition</span>
                <div className="grid grid-cols-3 gap-2">
                  {(["Unfurnished", "Semi-Furnished", "Fully Furnished"] as const).map((furn) => (
                    <button
                      key={furn}
                      type="button"
                      onClick={() => setForm((f) => ({ ...f, furnishing: furn }))}
                      className={`focus-ring rounded-xl border py-2 text-[12px] font-medium transition-colors ${
                        form.furnishing === furn
                          ? "border-[#012d1d] bg-[#012d1d] text-white"
                          : "border-black/[0.08] bg-[#f6f3f5] text-[#414844] hover:bg-[#f0edef]"
                      }`}
                    >
                      {furn}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            <label className="block space-y-1.5">
              <span className="text-[11px] font-medium text-[#414844]">
                Amenities (comma-separated)
              </span>
              <input
                value={amenitiesText}
                onChange={(e) => setAmenitiesText(e.target.value)}
                placeholder="parking, balcony, lift, power backup"
                className="focus-ring w-full rounded-xl border border-black/[0.08] bg-[#f6f3f5] px-3 py-2.5 text-[13px] text-[#1b1b1d]"
              />
            </label>

            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-[#f6f3f5] px-4 py-3">
              <label className="inline-flex cursor-pointer items-center gap-2.5 text-[13px] font-medium text-[#1b1b1d]">
                <input
                  type="checkbox"
                  checked={form.pet_friendly}
                  onChange={(e) => setForm((f) => ({ ...f, pet_friendly: e.target.checked }))}
                  className="h-4 w-4 rounded accent-[#012d1d]"
                />
                Pet-Friendly Unit
              </label>

              <button
                type="submit"
                disabled={submitting}
                className="focus-ring inline-flex min-h-[42px] items-center gap-2 rounded-xl bg-[#012d1d] px-5 text-[13px] font-semibold text-white transition hover:bg-[#1b4332] disabled:opacity-50"
              >
                {submitting ? "Publishing..." : "Publish to Scout Network"}
              </button>
            </div>
          </form>
        )}

        {/* Upcoming Site Visits Queue */}
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <CalendarCheck className="h-4 w-4 text-[#012d1d]" />
              <h3 className="text-[16px] font-semibold text-[#1b1b1d]">
                Upcoming Site Visits &amp; Tenant Queue
              </h3>
              <span className="rounded-full bg-[#f0edef] px-2 py-0.5 font-mono text-[11px] text-[#414844]">
                {bookings.length}
              </span>
            </div>
          </div>

          {bookings.length === 0 ? (
            <div className="rounded-2xl border border-black/[0.06] bg-white p-6 text-[13px] text-[#717973]">
              No site visits booked yet. Bookings made from Renter Scout appear here automatically.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              {bookings.map((b) => (
                <div
                  key={b.confirmation_code}
                  className="rounded-2xl border border-black/[0.08] bg-white p-4 shadow-2xs flex flex-col justify-between gap-3.5"
                >
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[12px] font-semibold text-[#1b1b1d]">
                        #{b.confirmation_code}
                      </span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                          b.status === "confirmed"
                            ? "bg-[#c1ecd4] text-[#0e5138]"
                            : b.status === "cancelled"
                              ? "bg-red-100 text-red-700"
                              : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {b.status === "pending"
                          ? "Action Required"
                          : b.status === "confirmed"
                            ? "Confirmed"
                            : "Cancelled"}
                      </span>
                    </div>
                    <div>
                      <p className="text-[14px] font-semibold text-[#1b1b1d]">{b.society_name}</p>
                      <p className="text-[12px] text-[#717973]">{b.neighborhood}</p>
                    </div>
                    <div className="flex items-center gap-2 rounded-xl bg-[#f6f3f5] px-3 py-2 text-[12px] text-[#414844]">
                      <Clock className="h-3.5 w-3.5 shrink-0 text-[#012d1d]" />
                      <span className="tabular-nums font-medium">{b.slot_iso}</span>
                    </div>
                  </div>

                  {b.status === "pending" && (
                    <div className="flex items-center gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => handleBookingAction(b.confirmation_code, "confirmed")}
                        className="focus-ring inline-flex min-h-[40px] flex-1 items-center justify-center gap-1.5 rounded-xl bg-[#012d1d] px-3 text-[12px] font-semibold text-white hover:bg-[#1b4332]"
                      >
                        <Check className="h-3.5 w-3.5" />
                        Confirm Visit
                      </button>
                      <button
                        type="button"
                        onClick={() => handleBookingAction(b.confirmation_code, "cancelled")}
                        className="focus-ring inline-flex min-h-[40px] items-center justify-center gap-1 rounded-xl border border-black/[0.08] bg-white px-3 text-[12px] font-medium text-[#414844] hover:bg-[#f6f3f5]"
                      >
                        Decline
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Active Portfolio Inventory */}
        <section className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <Building2 className="h-4 w-4 text-[#012d1d]" />
              <h3 className="text-[16px] font-semibold text-[#1b1b1d]">
                Active Portfolio Inventory
              </h3>
              <span className="rounded-full bg-[#c1ecd4] px-2.5 py-0.5 tabular-nums text-[11px] font-semibold text-[#0e5138]">
                {totalActive} / {maxListings} Active
              </span>
            </div>

            <div className="inline-flex flex-wrap rounded-xl bg-[#f0edef] p-1">
              {(["All", "Koramangala", "Indiranagar", "HSR Layout"] as const).map((area) => (
                <button
                  key={area}
                  type="button"
                  onClick={() => setAreaFilter(area)}
                  className={`focus-ring rounded-lg px-3 py-1 text-[11px] font-medium transition-colors ${
                    areaFilter === area
                      ? "bg-[#012d1d] text-white"
                      : "text-[#414844] hover:text-[#1b1b1d]"
                  }`}
                >
                  {area} ({areaCounts[area]})
                </button>
              ))}
            </div>
          </div>

          <div className="overflow-hidden rounded-2xl border border-black/[0.08] bg-white shadow-2xs">
            <div className="hidden grid-cols-12 gap-3 border-b border-black/[0.06] bg-[#f6f3f5] px-5 py-2.5 text-[10px] font-semibold uppercase tracking-[0.06em] text-[#717973] md:grid">
              <div className="col-span-4">Society &amp; Unit</div>
              <div className="col-span-2">Specs</div>
              <div className="col-span-2">Micro-Market</div>
              <div className="col-span-2">Rent &amp; Deposit</div>
              <div className="col-span-2 text-right">Status</div>
            </div>

            <div className="divide-y divide-black/[0.06]">
              {filteredListings.map((item) => (
                <div
                  key={item.listing_id}
                  className="grid grid-cols-1 items-center gap-3 px-5 py-4 md:grid-cols-12"
                >
                  <div className="md:col-span-4 min-w-0 space-y-0.5">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-[14px] font-semibold text-[#1b1b1d]">
                        {item.society_name}
                      </span>
                      {item.source === "owner" && (
                        <span className="rounded-full bg-[#c1ecd4] px-2 py-0.5 text-[10px] font-semibold text-[#0e5138]">
                          Owner Added
                        </span>
                      )}
                    </div>
                    <p className="truncate text-[11px] text-[#717973]">
                      {item.amenities.length > 0 ? item.amenities.join(" · ") : item.furnishing}
                      {item.pet_friendly ? " · Pets OK" : ""}
                    </p>
                  </div>

                  <div className="md:col-span-2 text-[12px] text-[#414844]">
                    <span className="tabular-nums font-medium text-[#1b1b1d]">
                      {item.bedrooms_bhk} BHK
                    </span>
                    {item.sqft ? (
                      <span className="block tabular-nums text-[11px] text-[#717973]">
                        {item.sqft.toLocaleString("en-IN")} sq.ft
                      </span>
                    ) : null}
                  </div>

                  <div className="md:col-span-2">
                    <span className="inline-block rounded-lg border border-black/[0.06] bg-[#f6f3f5] px-2.5 py-1 text-[11px] font-medium text-[#414844]">
                      {item.neighborhood}
                    </span>
                  </div>

                  <div className="md:col-span-2">
                    <div className="tabular-nums text-[13px] font-semibold text-[#1b1b1d]">
                      ₹{item.rent_inr.toLocaleString("en-IN")}/mo
                    </div>
                    <div className="tabular-nums text-[11px] text-[#717973]">
                      Dep: ₹{item.deposit_inr.toLocaleString("en-IN")}
                    </div>
                  </div>

                  <div className="md:col-span-2 flex items-center justify-end gap-2.5">
                    <span className="text-[11px] font-medium text-[#414844]">
                      {item.is_active ? "Available" : "Off Market"}
                    </span>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={item.is_active}
                      aria-label={`Toggle availability for ${item.society_name}`}
                      onClick={() => handleToggle(item)}
                      className={`focus-ring relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ${
                        item.is_active ? "bg-[#012d1d]" : "bg-[#dcd9dc]"
                      }`}
                    >
                      <span
                        className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-xs transition duration-200 ${
                          item.is_active ? "translate-x-5" : "translate-x-0"
                        }`}
                      />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
