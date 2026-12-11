import React from 'react';

export const TableSkeleton: React.FC<{ rows?: number }> = ({ rows = 5 }) => (
  <div className="space-y-2.5 p-4" role="status" aria-live="polite" aria-label="Loading records">
    {Array.from({ length: rows }).map((_, i) => (
      <div key={i} className="h-9 w-full rounded skeleton-shimmer" />
    ))}
  </div>
);

export const CardSkeleton: React.FC = () => (
  <div className="bg-white border border-[#E2E8F0] rounded-md p-4 space-y-3" role="status" aria-live="polite">
    <div className="h-3.5 w-28 rounded skeleton-shimmer" />
    <div className="h-7 w-20 rounded skeleton-shimmer" />
  </div>
);
