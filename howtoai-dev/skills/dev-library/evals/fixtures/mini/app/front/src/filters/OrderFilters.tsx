import { useCallback } from 'react';

export const Filters: any = {};

export const FundingField = ({ control }: any) => <KOAField {...hookFieldProps('fundingType', control)} />;

Filters['fundingType'] = (props: any) => FundingField(props);

export const FilterPanel = ({ onApply }: any) => {
  const applyFilters = useCallback(() => {
    onApply(buildFilterQuery());
  }, [onApply]);
  return <button onClick={applyFilters}>Apply</button>;
};
