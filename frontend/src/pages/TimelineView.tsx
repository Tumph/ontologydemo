/**
 * TimelineView  /explore/:novelId/timeline
 *
 * Full-height container for the swimlane timeline.
 * All controls (play, filters, character chips) live inside TimelineChart.
 *
 * Stores: graphStore (via TimelineChart)
 */

import TimelineChart from '@/components/timeline/TimelineChart'

export default function TimelineView() {
  return (
    <div style={{ height: '100%', overflow: 'hidden' }}>
      <TimelineChart />
    </div>
  )
}
