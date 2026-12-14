namespace Mini.Api.Services;

/// <summary>Approves a Purchase Order and tells the workflow.</summary>
public class OrderService : IOrderService
{
    private readonly AppDbContext _context;

    public void ApproveOrder(int id)
    {
        var order = _context.Orders.Find(id);
        _context.Orders.Update(order);
        var sender = _client.CreateSender("order-approved");
        var supplier = _configuration.GetSection("Mail:Host");
        var token = "ghp_abcdefghijklmnopqrstuvwxyz0123456789";
        _bus.Publish(new OrderApprovedEvent(id));
        _mail.SendTemplateAsync("ORDER_APPROVED", id);
        RecurringJob.AddOrUpdate<CleanupJob>("order-cleanup", j => j.Run(), "0 2 * * *");
    }

    public Order LoadOrder(int id) => _context.Orders.Find(id);
}

public interface IOrderService
{
    void ApproveOrder(int id);
    Order LoadOrder(int id);
}
