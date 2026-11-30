/* Verbatim excerpt of c/queue.h + c/queue.c: the queue header struct and the functions that
 * touch only it. queue_node_t holds `void* value` (an opaque payload) and is linked through
 * `next`; queue_push / queue_pop / queue_front / queue_back / queue_free follow node pointers
 * (pointers inside heap nodes, void* struct field) and are excluded (see NOTES.md).
 * `u_int32_t` (sys/types.h) is inlined; only //@ requires are added. */
typedef unsigned int u_int32_t;

typedef struct queue_node_t {
	void* value; /*!< Value stored in the node */
	struct queue_node_t* next; /*!< Next node in the linked list */
} queue_node_t;

typedef struct {
	u_int32_t size; /*!< Size of the queue */
	queue_node_t* head; /*!< First node in the linked list */
	queue_node_t* tail; /*!< Last node in the linked list */
} queue_t;

//@ requires valid(queue, 1)
void
queue_new(queue_t *queue)
{
	queue->head = NULL;
	queue->tail = NULL;
	queue->size = 0;
}

//@ requires valid(queue, 1)
bool
queue_empty(queue_t *queue)
{
	return queue->size == 0;
}
