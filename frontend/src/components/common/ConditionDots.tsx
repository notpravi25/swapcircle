import React from "react";

interface ConditionDotsProps {
  rating: number;
}

export const ConditionDots: React.FC<ConditionDotsProps> = ({ rating }) => {
  return (
    <span className="inline-flex items-center gap-1 align-middle" aria-label={`${rating} of 5`}>
      {[1, 2, 3, 4, 5].map((dot) => (
        <span
          key={dot}
          className={`w-2 h-2 rounded-full ${
            dot <= rating ? "bg-[#C86D44]" : "bg-[#E5DBD0]"
          }`}
        />
      ))}
    </span>
  );
};
