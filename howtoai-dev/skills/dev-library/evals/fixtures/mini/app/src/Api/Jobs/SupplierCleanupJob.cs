namespace Mini.Api.Jobs;

public class SupplierCleanupJob
{
    [DisableConcurrentExecution(600)]
    public async Task CleanSuppliers()
    {
        var suppliers = _context.Suppliers.AsSplitQuery().ToList();
        _context.ChangeTracker.Clear();
    }
}
