import { useCallback, useEffect, useState } from "react";
import {
  Building2,
  CalendarCheck,
  Check,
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

export function OwnerPortal() {
  const [listings, setListings] = useState<OwnerListing[]>([]);
  const [totalActive, setTotalActive] = useState(0);
  const [maxListings, setMaxListings] = useState(15);
  const [bookings, setBookings] = useState<OwnerBooking[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [showAddForm, setShowAddForm] = useState(false);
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
    <div className="flex-1 overflow-y-auto bg-[#ffffff] px-4 py-6 sm:px-8">
      <div className="mx-auto max-w-5xl space-y-8">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-black/[0.06] pb-4">
          <div>
            <h2 className="text-[19px] font-semibold tracking-tight text-[#1d1d1f]">
              Owner Portal
            </h2>
            <p className="mt-0.5 text-[13px] text-[#6e6e73]">
              Manage live rental inventory and respond to renter site-visit requests.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={loadData}
              disabled={loading}
              className="focus-ring inline-flex min-h-[44px] items-center gap-1.5 rounded-full border border-black/[0.1] bg-[#f5f5f7] px-3.5 text-[13px] font-medium text-[#1d1d1f] transition-colors hover:bg-black/[0.06] disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>
            <button
              type="button"
              onClick={() => setShowAddForm((v) => !v)}
              disabled={totalActive >= maxListings && !showAddForm}
              className="focus-ring inline-flex min-h-[44px] items-center gap-1.5 rounded-full bg-[#1b4332] px-4 text-[13px] font-medium text-white transition-colors hover:bg-[#143326] disabled:opacity-50"
            >
              <Plus className="h-4 w-4" />
              Add Listing
            </button>
          </div>
        </div>

        {error && (
          <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-[13px] text-red-700">
            {error}
          </div>
        )}

        {showAddForm && (
          <form
            onSubmit={handleCreate}
            className="rounded-2xl border border-black/[0.08] bg-[#f5f5f7] p-5 space-y-4"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-[#1b4332]" />
                <h3 className="text-[14px] font-semibold text-[#1d1d1f]">
                  Publish New Property (Zero-PII Verified)
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setShowAddForm(false)}
                className="focus-ring rounded-lg p-1.5 text-[#6e6e73] hover:bg-black/[0.06]"
                aria-label="Close form"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <label className="block space-y-1">
                <span className="text-[12px] font-medium text-[#6e6e73]">Neighborhood</span>
                <select
                  value={form.neighborhood}
                  onChange={(e) =>
                    setForm((f) => ({
                      ...f,
                      neighborhood: e.target.value as OwnerListingCreatePayload["neighborhood"],
                    }))
                  }
                  className="focus-ring w-full rounded-xl border border-black/[0.1] bg-white px-3 py-2 text-[13px] text-[#1d1d1f]"
                >
                  <option value="Koramangala">Koramangala</option>
                  <option value="Indiranagar">Indiranagar</option>
                  <option value="HSR Layout">HSR Layout</option>
                </select>
              </label>

              <label className="block space-y-1">
                <span className="text-[12px] font-medium text-[#6e6e73]">Sub-locality</span>
                <input
                  required
                  value={form.sub_locality}
                  onChange={(e) => setForm((f) => ({ ...f, sub_locality: e.target.value }))}
                  placeholder="e.g. 4th Block"
                  className="focus-ring w-full rounded-xl border border-black/[0.1] bg-white px-3 py-2 text-[13px] text-[#1d1d1f]"
                />
              </label>

              <label className="block space-y-1">
                <span className="text-[12px] font-medium text-[#6e6e73]">Society / Building</span>
                <input
                  required
                  value={form.society_name}
                  onChange={(e) => setForm((f) => ({ ...f, society_name: e.target.value }))}
                  placeholder="e.g. Oakwood Residency"
                  className="focus-ring w-full rounded-xl border border-black/[0.1] bg-white px-3 py-2 text-[13px] text-[#1d1d1f]"
                />
              </label>

              <label className="block space-y-1">
                <span className="text-[12px] font-medium text-[#6e6e73]">Monthly Rent (INR)</span>
                <input
                  type="number"
                  required
                  min={5000}
                  max={500000}
                  value={form.rent_inr}
                  onChange={(e) => setForm((f) => ({ ...f, rent_inr: Number(e.target.value) }))}
                  className="focus-ring tabular-nums w-full rounded-xl border border-black/[0.1] bg-white px-3 py-2 text-[13px] text-[#1d1d1f]"
                />
              </label>

              <label className="block space-y-1">
                <span className="text-[12px] font-medium text-[#6e6e73]">Deposit (INR)</span>
                <input
                  type="number"
                  required
                  min={0}
                  value={form.deposit_inr}
                  onChange={(e) => setForm((f) => ({ ...f, deposit_inr: Number(e.target.value) }))}
                  className="focus-ring tabular-nums w-full rounded-xl border border-black/[0.1] bg-white px-3 py-2 text-[13px] text-[#1d1d1f]"
                />
              </label>

              <label className="block space-y-1">
                <span className="text-[12px] font-medium text-[#6e6e73]">Bedrooms (BHK)</span>
                <input
                  type="number"
                  required
                  min={1}
                  max={6}
                  value={form.bedrooms_bhk}
                  onChange={(e) => setForm((f) => ({ ...f, bedrooms_bhk: Number(e.target.value) }))}
                  className="focus-ring tabular-nums w-full rounded-xl border border-black/[0.1] bg-white px-3 py-2 text-[13px] text-[#1d1d1f]"
                />
              </label>

              <label className="block space-y-1">
                <span className="text-[12px] font-medium text-[#6e6e73]">Area (Sq.ft)</span>
                <input
                  type="number"
                  min={200}
                  value={form.sqft ?? ""}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, sqft: e.target.value ? Number(e.target.value) : null }))
                  }
                  className="focus-ring tabular-nums w-full rounded-xl border border-black/[0.1] bg-white px-3 py-2 text-[13px] text-[#1d1d1f]"
                />
              </label>

              <label className="block space-y-1">
                <span className="text-[12px] font-medium text-[#6e6e73]">Furnishing</span>
                <select
                  value={form.furnishing}
                  onChange={(e) =>
                    setForm((f) => ({
                      ...f,
                      furnishing: e.target.value as OwnerListingCreatePayload["furnishing"],
                    }))
                  }
                  className="focus-ring w-full rounded-xl border border-black/[0.1] bg-white px-3 py-2 text-[13px] text-[#1d1d1f]"
                >
                  <option value="Semi-Furnished">Semi-Furnished</option>
                  <option value="Fully Furnished">Fully Furnished</option>
                  <option value="Unfurnished">Unfurnished</option>
                </select>
              </label>

              <label className="block space-y-1">
                <span className="text-[12px] font-medium text-[#6e6e73]">
                  Amenities (comma-separated)
                </span>
                <input
                  value={amenitiesText}
                  onChange={(e) => setAmenitiesText(e.target.value)}
                  placeholder="parking, balcony, lift"
                  className="focus-ring w-full rounded-xl border border-black/[0.1] bg-white px-3 py-2 text-[13px] text-[#1d1d1f]"
                />
              </label>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <label className="inline-flex items-center gap-2 text-[13px] text-[#1d1d1f]">
                <input
                  type="checkbox"
                  checked={form.pet_friendly}
                  onChange={(e) => setForm((f) => ({ ...f, pet_friendly: e.target.checked }))}
                  className="h-4 w-4 rounded accent-[#1b4332]"
                />
                Pet-friendly property
              </label>

              <button
                type="submit"
                disabled={submitting}
                className="focus-ring inline-flex min-h-[44px] items-center gap-2 rounded-full bg-[#1b4332] px-5 text-[13px] font-medium text-white transition-colors hover:bg-[#143326] disabled:opacity-50"
              >
                {submitting ? "Publishing..." : "Publish Listing"}
              </button>
            </div>
          </form>
        )}

        {/* Site-Visit Bookings Queue */}
        <section className="space-y-3">
          <div className="flex items-center gap-2">
            <CalendarCheck className="h-4 w-4 text-[#1b4332]" />
            <h3 className="text-[15px] font-semibold text-[#1d1d1f]">
              Site-Visit Bookings ({bookings.length})
            </h3>
          </div>

          {bookings.length === 0 ? (
            <div className="rounded-2xl border border-black/[0.06] bg-[#f5f5f7] p-5 text-[13px] text-[#6e6e73]">
              No site visits booked yet. Bookings made from Renter Scout appear here automatically.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {bookings.map((b) => (
                <div
                  key={b.confirmation_code}
                  className="rounded-2xl border border-black/[0.08] bg-[#f5f5f7] p-4 flex flex-col justify-between gap-3"
                >
                  <div className="space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[12px] font-semibold text-[#1b4332]">
                        {b.confirmation_code}
                      </span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium capitalize ${
                          b.status === "confirmed"
                            ? "bg-emerald-100 text-emerald-800"
                            : b.status === "cancelled"
                              ? "bg-red-100 text-red-700"
                              : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {b.status}
                      </span>
                    </div>
                    <p className="text-[14px] font-semibold text-[#1d1d1f]">
                      {b.society_name}
                    </p>
                    <p className="text-[12px] text-[#6e6e73]">
                      {b.neighborhood} · Slot:{" "}
                      <span className="tabular-nums font-medium text-[#1d1d1f]">
                        {b.slot_iso}
                      </span>
                    </p>
                  </div>

                  {b.status === "pending" && (
                    <div className="flex items-center gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => handleBookingAction(b.confirmation_code, "confirmed")}
                        className="focus-ring inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl bg-[#1b4332] px-3 text-[12px] font-medium text-white hover:bg-[#143326]"
                      >
                        <Check className="h-3.5 w-3.5" />
                        Confirm Visit
                      </button>
                      <button
                        type="button"
                        onClick={() => handleBookingAction(b.confirmation_code, "cancelled")}
                        className="focus-ring inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl border border-black/[0.1] bg-white px-3 text-[12px] font-medium text-[#1d1d1f] hover:bg-black/[0.04]"
                      >
                        <X className="h-3.5 w-3.5" />
                        Decline
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Property Inventory */}
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Building2 className="h-4 w-4 text-[#1b4332]" />
              <h3 className="text-[15px] font-semibold text-[#1d1d1f]">
                Property Inventory
              </h3>
            </div>
            <span className="tabular-nums text-[12px] font-medium text-[#6e6e73]">
              {totalActive} / {maxListings} active listings
            </span>
          </div>

          <div className="divide-y divide-black/[0.06] overflow-hidden rounded-2xl border border-black/[0.08] bg-white">
            {listings.map((item) => (
              <div
                key={item.listing_id}
                className="flex flex-wrap items-center justify-between gap-4 px-4 py-3.5"
              >
                <div className="min-w-0 space-y-0.5">
                  <div className="flex items-center gap-2">
                    <span className="truncate text-[14px] font-semibold text-[#1d1d1f]">
                      {item.society_name}
                    </span>
                    <span className="rounded-full bg-[#f5f5f7] px-2 py-0.5 text-[11px] font-medium text-[#6e6e73]">
                      {item.bedrooms_bhk} BHK
                    </span>
                    {item.source === "owner" && (
                      <span className="rounded-full bg-[#1b4332]/10 px-2 py-0.5 text-[11px] font-medium text-[#1b4332]">
                        Owner Added
                      </span>
                    )}
                  </div>
                  <p className="text-[12px] text-[#6e6e73]">
                    {item.neighborhood} ({item.sub_locality}) · {item.furnishing}
                    {item.sqft ? ` · ${item.sqft} sq.ft` : ""}
                  </p>
                  {item.amenities.length > 0 && (
                    <p className="text-[11px] text-[#6e6e73]">
                      Amenities: {item.amenities.join(", ")}
                      {item.pet_friendly ? ", pet-friendly" : ""}
                    </p>
                  )}
                </div>

                <div className="flex items-center gap-4">
                  <div className="text-right">
                    <div className="tabular-nums text-[14px] font-semibold text-[#1d1d1f]">
                      ₹{item.rent_inr.toLocaleString("en-IN")}/mo
                    </div>
                    <div className="tabular-nums text-[11px] text-[#6e6e73]">
                      Dep: ₹{item.deposit_inr.toLocaleString("en-IN")}
                    </div>
                  </div>

                  <button
                    type="button"
                    onClick={() => handleToggle(item)}
                    className={`focus-ring min-h-[44px] rounded-full px-3.5 text-[12px] font-medium transition-colors ${
                      item.is_active
                        ? "bg-emerald-100 text-emerald-800 hover:bg-emerald-200"
                        : "bg-[#f5f5f7] text-[#6e6e73] hover:bg-black/[0.08]"
                    }`}
                  >
                    {item.is_active ? "Available" : "Not for rent"}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
