/**
 * Timeline component.
 *
 * Displays narrative events and character appearances along a horizontal
 * chapter-by-chapter timeline.  Built with D3.js scales and axes.
 *
 * Data source: edges annotated with `chapter` numbers from the graph store.
 * The timeline aggregates edges by chapter and renders a swimlane per
 * character showing which chapters they appear in.
 *
 * Interactions:
 *  - Click a chapter segment to filter the main graph to that chapter
 *  - Hover to see a tooltip with the events in that chapter
 */

import type { FC } from 'react'

const Timeline: FC = () => {
  // TODO: derive chapter-grouped events from graphStore.graphData.edges,
  //       render D3 swimlane chart, wire chapter-click filter to graphStore

  return (
    <div className="timeline">
      <p>Timeline — not yet implemented</p>
    </div>
  )
}

export default Timeline
