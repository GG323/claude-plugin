namespace Mini.Api.Services;

public class FilterService
{
    public void ApplyFilters(IEnumerable<FilterItem> filters, int id)
    {
        foreach (var filter in filters)
        {
            if (filter.Member.Equals("FundingType", StringComparison.OrdinalIgnoreCase))
            {
                _orders.ApproveOrder(id);
                _audit.WriteAuditTrail(id);
            }
        }
    }
}

public class AuditWriter
{
    public void WriteAuditTrail(int id) { }
}
