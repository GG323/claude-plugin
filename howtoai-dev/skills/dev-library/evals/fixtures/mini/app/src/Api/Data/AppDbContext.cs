namespace Mini.Api.Data;

public class AppDbContext : DbContext
{
    public DbSet<Order> Orders { get; set; }
    public DbSet<Supplier> Suppliers { get; set; }
}

public class Order { public int Id { get; set; } public string Title { get; set; } }
