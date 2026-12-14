namespace Mini.Api;

public class Program
{
    public async Task RegisterJobs(IAppBackgroundJobClient client)
    {
        await client.AddOrUpdateRecurringJob<SupplierCleanupJob>(job => job.CleanSuppliers());
    }
}
