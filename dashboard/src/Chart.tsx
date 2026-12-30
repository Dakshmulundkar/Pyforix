import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Legend,
  Tooltip,
} from "recharts";
import type { Report } from "./Metrics";
export default function Chart({ samples }: { samples: Report["samples"] }) {
  return (
    <ResponsiveContainer width="100%" height={220}>
      <LineChart data={samples}>
        <XAxis dataKey="seq" />
        <YAxis
          width={80}
          tickFormatter={(n: number) => (n / 1048576).toFixed(1) + " MiB"}
        />
        <Legend />
        <Tooltip
          contentStyle={{
            background: "#181d24",
            borderColor: "#383c46",
            borderRadius: 8,
          }}
        />
        <Line
          isAnimationActive={false}
          dataKey="rss_bytes"
          name="RSS"
          dot={false}
          stroke="#baa4ff"
        />
        <Line
          isAnimationActive={false}
          dataKey="python_current_bytes"
          name="Python"
          dot={false}
          stroke="#b1ef74"
        />
        <Line
          isAnimationActive={false}
          dataKey="python_peak_bytes"
          name="Python peak"
          dot={false}
          stroke="#ffb775"
        />
      </LineChart>
    </ResponsiveContainer>
  );
}
