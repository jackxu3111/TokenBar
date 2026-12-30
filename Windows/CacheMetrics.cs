using System;

namespace TokenBar
{
    public sealed class CacheMetrics
    {
        public long Reads, Writes, PricedReads, PricedWrites;
        public long Unverified, Fallback, Missing;
        public double ReadDelta, WriteDelta;
        double volume, covered;

        public double? Coverage => volume > 0 ? (double?)(covered / volume) : null;
        public double? Delta => covered > 0 ? (double?)(ReadDelta + WriteDelta) : null;

        // JavaScriptSerializer decodes small integers as Int32 and larger ones as Int64.
        static bool ValidCount(object value, long limit)
        {
            if (!(value is int || value is long)) return false;
            long count = Convert.ToInt64(value);
            return count >= 0 && count <= limit;
        }

        public void Add(object[] row, double[] rates, PriceSource source)
        {
            long read = Math.Max(0, Convert.ToInt64(row[7])), write = Math.Max(0, Convert.ToInt64(row[8]));
            if (read == 0 && write == 0) return;
            Reads = Total.ClampedAdd(Reads, read);
            Writes = Total.ClampedAdd(Writes, write);
            volume += (double)read + write;

            long r = 0, w = 0;
            if (row.Length >= 14 && (string)row[9] == "local" && ((string)row[1] == "claude" || (string)row[1] == "codex")
                && ValidCount(row[12], read) && ValidCount(row[13], write))
            {
                r = Convert.ToInt64(row[12]);
                w = Convert.ToInt64(row[13]);
            }
            Unverified = Total.ClampedAdd(Unverified, Total.ClampedAdd(read - r, write - w));
            if (r == 0 && w == 0) return;
            if (source == PriceSource.Fallback)
            {
                Fallback = Total.ClampedAdd(Fallback, Total.ClampedAdd(r, w));
                return;
            }
            if (rates == null || rates.Length != 4 || source == PriceSource.Missing)
            {
                Missing = Total.ClampedAdd(Missing, Total.ClampedAdd(r, w));
                return;
            }
            // Reference zeroes may be placeholders. Custom zeroes are deliberate.
            bool custom = source == PriceSource.Custom || source == PriceSource.InheritedCustom;
            long pricedRead = custom || (rates[0] > 0 && rates[2] > 0) ? r : 0;
            long pricedWrite = custom || (rates[0] > 0 && rates[3] > 0) ? w : 0;
            Missing = Total.ClampedAdd(Missing, Total.ClampedAdd(r - pricedRead, w - pricedWrite));
            PricedReads = Total.ClampedAdd(PricedReads, pricedRead);
            PricedWrites = Total.ClampedAdd(PricedWrites, pricedWrite);
            covered += (double)pricedRead + pricedWrite;
            ReadDelta += pricedRead * (rates[0] - rates[2]) / 1000000.0;
            WriteDelta += pricedWrite * (rates[0] - rates[3]) / 1000000.0;
        }
    }
}
